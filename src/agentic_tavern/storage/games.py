"""Saved games.

games/<game_id>/
    state.json              the current (canonical) state
    turn-N.json             snapshot of the state *before* turn N (undo, swipes, forks); only the latest turns
                            keep theirs (``[game] undo_turns``) ...
    turn-N.keep.json        ... except the snapshots taken at the start of a scene or a chapter, kept for good
    swipes/turn-N/vK.json   swipe variants: alternative states *after* turn N (only for the latest turn)
    traces/turn-N.jsonl     the LLM calls of the steps of turn N (``traces``); the state files leave them out
    portrait.png            the player's portrait (or .jpg / .webp) as it was when the game started, if any
"""

import json
import re
import shutil
from typing import TYPE_CHECKING, TypedDict

from agentic_tavern.game.migrations import load_game
from agentic_tavern.util import local_time

from . import portraits, traces
from .files import checked_id, timestamp_id, write_model

if TYPE_CHECKING:
    from pathlib import Path

    from agentic_tavern.game.state import Entry, GameState
    from agentic_tavern.llm.trace import LLMCall


def _read(path: Path) -> GameState | None:
    """The game saved at ``path``, whatever version saved it; None if there is none (ValueError if it does not parse)."""
    if not path.exists():
        return None
    return load_game(json.loads(path.read_text(encoding="utf-8")))


PORTRAIT = "portrait"
_SNAPSHOT = re.compile(r"turn-(\d+)(\.keep)?\.json")


class GameListing(TypedDict):
    game_id: str
    title: str
    card_id: str
    player_name: str
    turn: int
    created_at: str
    updated: float  # file mtime


class GameStore:
    def __init__(self, root: Path) -> None:
        self.root = root

    @staticmethod
    def new_id() -> str:
        return timestamp_id()

    def _dir(self, game_id: str) -> Path:
        return self.root / checked_id(game_id)

    def _write(self, path: Path, game: GameState) -> None:
        """Write a state file of ``game`` (state, snapshot, variant): its new LLM calls go to the trace files."""
        traces.flush(self._dir(game.game_id), game)
        write_model(path, game)

    def save(self, game: GameState) -> None:
        self._write(self._dir(game.game_id) / "state.json", game)

    def load(self, game_id: str) -> GameState:
        """FileNotFoundError for an unknown game."""
        game = _read(self._dir(game_id) / "state.json")
        if game is None:
            raise FileNotFoundError(game_id)
        return game

    def calls(self, game_id: str, entry: Entry) -> list[LLMCall]:
        """The LLM calls of a step entry of the game."""
        return traces.calls(self._dir(game_id), entry)

    # --- the player's portrait -------------------------------------------------------------------------------

    def portrait(self, game_id: str) -> Path | None:
        return portraits.find(self._dir(game_id), PORTRAIT)

    def set_portrait(self, game_id: str, source: Path | None) -> None:
        portraits.copy(source, self._dir(game_id), PORTRAIT)

    # --- undo ---------------------------------------------------------------------------------------------------

    def _snapshot(self, game_id: str, turn: int) -> Path:
        """The snapshot from before ``turn``: the kept one if there is one, else the plain name (may not exist)."""
        d = self._dir(game_id)
        kept = d / f"turn-{turn}.keep.json"
        return kept if kept.exists() else d / f"turn-{turn}.json"

    def _snapshots(self, game_id: str) -> list[tuple[int, bool, Path]]:
        """Every snapshot of the game: (the turn it precedes, kept for good, path)."""
        d = self._dir(game_id)
        if not d.exists():
            return []
        found = ((_SNAPSHOT.fullmatch(p.name), p) for p in d.iterdir())
        return [(int(m[1]), bool(m[2]), p) for m, p in found if m]

    def snapshot(self, game: GameState, undo_turns: int = 0) -> None:
        """Save the state as it is *before* turn ``game.turn + 1`` runs.

        Only the snapshots of the latest ``undo_turns`` turns are kept (0: all), and those taken at the start of a
        scene or a chapter (or of the game), so undo goes back that many turns and a fork can start from any of
        them. The traces of every turn stay.
        """
        turn = game.turn + 1
        d = self._dir(game.game_id)
        keep = (
            game.turn == game.scene_start_turn
        )  # a scene or chapter began with the turn just played
        plain, kept = d / f"turn-{turn}.json", d / f"turn-{turn}.keep.json"
        self._write(kept if keep else plain, game)
        (plain if keep else kept).unlink(missing_ok=True)
        if undo_turns:
            for n, for_good, path in self._snapshots(game.game_id):
                if not for_good and n <= turn - undo_turns:
                    path.unlink(missing_ok=True)

    def pop_snapshot(self, game: GameState) -> GameState | None:
        """Return the state from before the latest turn and delete that snapshot."""
        if game.turn < 1:
            return None
        path = self._snapshot(game.game_id, game.turn)
        previous = _read(path)
        if previous is not None:
            path.unlink()
        return previous

    def load_snapshot(self, game: GameState, turn: int | None = None) -> GameState | None:
        """The state before ``turn`` (default: the latest turn), without deleting the snapshot."""
        return _read(self._snapshot(game.game_id, game.turn if turn is None else turn))

    # --- swipes: alternative outcomes of the latest turn --------------------------------------------------------

    def _swipe_dir(self, game: GameState) -> Path:
        return self._dir(game.game_id) / "swipes" / f"turn-{game.turn}"

    def variant_count(self, game: GameState) -> int:
        d = self._swipe_dir(game)
        return len(list(d.glob("v*.json"))) if d.exists() else 0

    def save_variant(self, game: GameState, index: int | None = None) -> None:
        index = game.swipe_index if index is None else index
        self._write(self._swipe_dir(game) / f"v{index}.json", game)

    def load_variant(self, game: GameState, index: int) -> GameState | None:
        return _read(self._swipe_dir(game) / f"v{index}.json")

    def clear_swipes(self, game: GameState) -> None:
        """Moving on (a new turn, a chapter choice, undo) makes the latest turn's variants moot."""
        d = self._dir(game.game_id) / "swipes"
        if d.exists():
            shutil.rmtree(d, ignore_errors=True)

    # --- forks --------------------------------------------------------------------------------------------------

    def fork(self, game: GameState, turn: int) -> GameState:
        """Copy the game as it stood right after ``turn`` into a new game (with its undo history up to there)."""
        if turn == game.turn:
            source = game.model_copy(deep=True)
        else:
            # the state before turn+1 is the state after turn
            source = self.load_snapshot(game, turn + 1)
            if source is None or source.turn != turn:
                raise FileNotFoundError(
                    f"the state after turn {turn} is no longer kept: fork from a recent turn or the start of a scene"
                )
        new_id = self.new_id()
        title = re.sub(r" · fork @ turn \d+$", "", game.title)

        def adopt(state: GameState) -> GameState:
            state.game_id, state.title = new_id, f"{title} · fork @ turn {turn}"
            state.busy, state.current_step, state.swipe_index, state.swipe_count = False, "", 0, 1
            for e in state.transcript:
                e.streaming = False
            return state

        traces.copy(self._dir(game.game_id), self._dir(new_id), turn)
        forked = adopt(source)
        forked.created_at = local_time()
        forked.epoch = 0
        self.save(forked)
        self.set_portrait(new_id, self.portrait(game.game_id))
        # undo history, rewritten so an undo in the fork stays in the fork
        for n, for_good, path in sorted(self._snapshots(game.game_id)):
            snap = _read(path) if 1 <= n <= turn else None
            if snap is not None:
                target = self._dir(new_id) / (
                    f"turn-{n}.keep.json" if for_good else f"turn-{n}.json"
                )
                self._write(target, adopt(snap))
        return forked

    def list(self) -> list[GameListing]:
        if not self.root.exists():
            return []
        games: list[GameListing] = []
        for d in self.root.iterdir():
            path = d / "state.json"
            try:
                g = _read(path)
            except ValueError:
                continue
            if g is None:
                continue
            games.append(
                {
                    "game_id": g.game_id,
                    "title": g.title,
                    "card_id": g.card_id,
                    "player_name": g.player.name,
                    "turn": g.turn,
                    "created_at": g.created_at,
                    "updated": path.stat().st_mtime,
                }
            )
        return sorted(games, key=lambda g: g["updated"], reverse=True)
