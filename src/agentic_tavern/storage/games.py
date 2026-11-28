"""Saved games.

games/<game_id>/
    state.json              the current (canonical) state
    turn-N.json.gz          snapshot of the state *before* turn N (undo, swipes, forks), gzip-compressed; only the
                            latest turns keep theirs (``[game] undo_turns``) ...
    turn-N.keep.json.gz     ... except the snapshots taken at the start of a scene or a chapter, kept for good
                            (saves from before 0.4.2 have them as plain ``turn-N.json`` / ``turn-N.keep.json``, still
                            read; a 100-turn game's snapshots took 74 MB plain, devel/docs/experiments/
                            0.4.x-phase0-final-run.md)
    swipes/turn-N/vK.json   swipe variants: alternative states *after* turn N (only for the latest turn)
    traces/turn-N.jsonl     the LLM calls of the steps of turn N (``traces``); the state files leave them out
    portrait.png            the player's portrait (or .jpg / .webp) as it was when the game started, if any
"""

import gzip
import json
import re
import shutil
from typing import TYPE_CHECKING, TypedDict

from agentic_tavern.game.migrations import load_game
from agentic_tavern.util import local_time

from . import portraits, traces
from .files import checked_id, timestamp_id, write_atomic_bytes, write_model

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from agentic_tavern.game.state import Entry, GameState
    from agentic_tavern.llm.trace import LLMCall


def _read(path: Path) -> GameState | None:
    """The game saved at ``path``, whatever version saved it; None if there is none (ValueError if it does not parse)."""
    if not path.exists():
        return None
    data = path.read_bytes()
    if path.suffix == GZ:
        data = gzip.decompress(data)
    return load_game(json.loads(data.decode("utf-8")))


PORTRAIT = "portrait"
GZ = ".gz"
GZ_LEVEL = 6  # a 4.7 MB state compresses to 0.86 MB (5.5x) in about 0.1 s
_SNAPSHOT = re.compile(r"turn-(\d+)(\.keep)?\.json(\.gz)?")


def _snapshot_names(turn: int) -> list[str]:
    """The names a snapshot from before ``turn`` may have, the one this version writes first in each pair."""
    return [
        f"turn-{turn}.keep.json{GZ}",
        f"turn-{turn}.keep.json",
        f"turn-{turn}.json{GZ}",
        f"turn-{turn}.json",
    ]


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
        """Write a state file of ``game`` (state, snapshot, variant): its new LLM calls go to the trace files. A path
        ending in ``.gz`` is written gzip-compressed."""
        traces.flush(self._dir(game.game_id), game)
        if path.suffix == GZ:
            write_atomic_bytes(
                path, gzip.compress(game.model_dump_json().encode("utf-8"), GZ_LEVEL)
            )
        else:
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

    def game_calls(self, game: GameState) -> list[LLMCall]:
        """Every call of the game's steps, without prompts and answers (``traces.game_calls``)."""
        return traces.game_calls(self._dir(game.game_id), game)

    # --- the player's portrait -------------------------------------------------------------------------------

    def portrait(self, game_id: str) -> Path | None:
        return portraits.find(self._dir(game_id), PORTRAIT)

    def set_portrait(self, game_id: str, source: Path | None) -> None:
        portraits.copy(source, self._dir(game_id), PORTRAIT)

    # --- undo ---------------------------------------------------------------------------------------------------

    def _snapshot(self, game_id: str, turn: int) -> Path:
        """The snapshot from before ``turn``: the kept one if there is one, compressed or not, else the rolling one
        (the path may not exist)."""
        d = self._dir(game_id)
        found = next((d / n for n in _snapshot_names(turn) if (d / n).exists()), None)
        return found or d / f"turn-{turn}.json{GZ}"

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
        kept, _, plain, _ = (d / n for n in _snapshot_names(turn))
        target = kept if keep else plain
        self._write(target, game)
        for n in _snapshot_names(
            turn
        ):  # an earlier snapshot of this turn (undone, or from an older version)
            if d / n != target:
                (d / n).unlink(missing_ok=True)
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

    def rewrite(
        self, game: GameState, after_turn: int, change: Callable[[GameState], object]
    ) -> int:
        """TASK-047.8: apply ``change`` to every saved state that holds turn ``after_turn``: the undo snapshots from
        before later turns and the latest turn's swipe variants, so an edit of an earlier message survives an undo, a
        reroll and a swipe. Returns how many were rewritten."""
        done = 0
        for n, _, path in self._snapshots(game.game_id):
            state = _read(path) if n > after_turn else None
            if state is not None:
                change(state)
                self._write(path, state)
                done += 1
        for i in range(self.variant_count(game)):
            state = self.load_variant(game, i)
            if state is not None and game.turn > after_turn:
                change(state)
                self.save_variant(state, i)
                done += 1
        return done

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
                    f"turn-{n}.keep.json{GZ}" if for_good else f"turn-{n}.json{GZ}"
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
