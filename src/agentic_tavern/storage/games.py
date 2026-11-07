"""Saved games.

games/<game_id>/
    state.json              the current (canonical) state
    turn-N.json             snapshot of the state *before* turn N (undo, swipes, forks)
    swipes/turn-N/vK.json   swipe variants: alternative states *after* turn N (only for the latest turn)
    portrait.png            the player's portrait (or .jpg / .webp) as it was when the game started, if any
"""

import json
import re
import shutil
from typing import TYPE_CHECKING, TypedDict

from agentic_tavern.game.migrations import load_game
from agentic_tavern.util import local_time

from . import portraits
from .files import checked_id, timestamp_id, write_model

if TYPE_CHECKING:
    from pathlib import Path

    from agentic_tavern.game.state import GameState


def _read(path: Path) -> GameState | None:
    """The game saved at ``path``, whatever version saved it; None if there is none (ValueError if it does not parse)."""
    if not path.exists():
        return None
    return load_game(json.loads(path.read_text(encoding="utf-8")))


PORTRAIT = "portrait"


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

    def save(self, game: GameState) -> None:
        write_model(self._dir(game.game_id) / "state.json", game)

    def load(self, game_id: str) -> GameState:
        """FileNotFoundError for an unknown game."""
        game = _read(self._dir(game_id) / "state.json")
        if game is None:
            raise FileNotFoundError(game_id)
        return game

    # --- the player's portrait -------------------------------------------------------------------------------

    def portrait(self, game_id: str) -> Path | None:
        return portraits.find(self._dir(game_id), PORTRAIT)

    def set_portrait(self, game_id: str, source: Path | None) -> None:
        portraits.copy(source, self._dir(game_id), PORTRAIT)

    # --- undo ---------------------------------------------------------------------------------------------------

    def _snapshot(self, game_id: str, turn: int) -> Path:
        return self._dir(game_id) / f"turn-{turn}.json"

    def snapshot(self, game: GameState) -> None:
        """Save the state as it is *before* turn ``game.turn + 1`` runs."""
        write_model(self._snapshot(game.game_id, game.turn + 1), game)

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
        write_model(self._swipe_dir(game) / f"v{index}.json", game)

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
            source = self.load_snapshot(
                game, turn + 1
            )  # the state before turn+1 is the state after turn
            if source is None or source.turn != turn:
                raise FileNotFoundError(f"no saved state after turn {turn}")
        new_id = self.new_id()
        title = re.sub(r" · fork @ turn \d+$", "", game.title)

        def adopt(state: GameState) -> GameState:
            state.game_id, state.title = new_id, f"{title} · fork @ turn {turn}"
            state.busy, state.current_step, state.swipe_index, state.swipe_count = False, "", 0, 1
            for e in state.transcript:
                e.streaming = False
            return state

        forked = adopt(source)
        forked.created_at = local_time()
        forked.epoch = 0
        self.save(forked)
        self.set_portrait(new_id, self.portrait(game.game_id))
        for n in range(
            1, turn + 1
        ):  # undo history, rewritten so an undo in the fork stays in the fork
            snap = self.load_snapshot(game, n)
            if snap is not None:
                write_model(self._snapshot(new_id, n), adopt(snap))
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
