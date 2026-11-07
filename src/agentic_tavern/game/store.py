"""Game persistence.

games/<game_id>/
    state.json              the current (canonical) state
    turn-N.json             snapshot of the state *before* turn N (undo, swipes, forks)
    swipes/turn-N/vK.json   swipe variants: alternative states *after* turn N (only for the latest turn)
"""

import re
import shutil
import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from agentic_tavern import config

from .models import GameState

if TYPE_CHECKING:
    from pathlib import Path

_ID = re.compile(r"[\w-]+")


def new_game_id() -> str:
    return f"{datetime.now().astimezone():%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:4]}"


def _dir(game_id: str) -> Path:
    if not _ID.fullmatch(game_id):
        raise FileNotFoundError(game_id)
    return config.GAMES_DIR / game_id


def save(game: GameState) -> None:
    d = _dir(game.game_id)
    d.mkdir(parents=True, exist_ok=True)
    tmp = d / "state.json.tmp"
    tmp.write_text(game.model_dump_json(), encoding="utf-8")
    tmp.replace(d / "state.json")


def load(game_id: str) -> GameState:
    path = _dir(game_id) / "state.json"
    if not path.exists():
        raise FileNotFoundError(game_id)
    return GameState.model_validate_json(path.read_text(encoding="utf-8"))


def snapshot(game: GameState) -> None:
    """Save the state as it is *before* turn ``game.turn + 1`` runs."""
    d = _dir(game.game_id)
    d.mkdir(parents=True, exist_ok=True)
    (d / f"turn-{game.turn + 1}.json").write_text(game.model_dump_json(), encoding="utf-8")


def pop_snapshot(game: GameState) -> GameState | None:
    """Return the state from before the latest turn and delete that snapshot."""
    path = _dir(game.game_id) / f"turn-{game.turn}.json"
    if game.turn < 1 or not path.exists():
        return None
    previous = GameState.model_validate_json(path.read_text(encoding="utf-8"))
    path.unlink()
    return previous


def load_snapshot(game: GameState, turn: int | None = None) -> GameState | None:
    """The state before ``turn`` (default: the latest turn), without deleting the snapshot."""
    path = _dir(game.game_id) / f"turn-{game.turn if turn is None else turn}.json"
    return (
        GameState.model_validate_json(path.read_text(encoding="utf-8")) if path.exists() else None
    )


# --- swipes: alternative outcomes of the latest turn -------------------------------------


def _swipe_dir(game: GameState) -> Path:
    return _dir(game.game_id) / "swipes" / f"turn-{game.turn}"


def variant_count(game: GameState) -> int:
    d = _swipe_dir(game)
    return len(list(d.glob("v*.json"))) if d.exists() else 0


def save_variant(game: GameState, index: int | None = None) -> None:
    d = _swipe_dir(game)
    d.mkdir(parents=True, exist_ok=True)
    (d / f"v{game.swipe_index if index is None else index}.json").write_text(
        game.model_dump_json(), encoding="utf-8"
    )


def load_variant(game: GameState, index: int) -> GameState | None:
    path = _swipe_dir(game) / f"v{index}.json"
    return (
        GameState.model_validate_json(path.read_text(encoding="utf-8")) if path.exists() else None
    )


def clear_swipes(game: GameState) -> None:
    """Moving on (a new turn, a chapter choice, undo) makes the latest turn's variants moot."""
    d = _dir(game.game_id) / "swipes"
    if d.exists():
        shutil.rmtree(d, ignore_errors=True)


# --- forks ------------------------------------------------------------------------------------


def fork(game: GameState, turn: int) -> GameState:
    """Copy the game as it stood right after ``turn`` into a new game (with its undo history up to there)."""
    if turn == game.turn:
        source = game.model_copy(deep=True)
    else:
        source = load_snapshot(game, turn + 1)  # the state before turn+1 is the state after turn
        if source is None or source.turn != turn:
            raise FileNotFoundError(f"no saved state after turn {turn}")
    new_id = new_game_id()
    title = re.sub(r" · fork @ turn \d+$", "", game.title)

    def adopt(state: GameState) -> GameState:
        state.game_id, state.title = new_id, f"{title} · fork @ turn {turn}"
        state.busy, state.current_step, state.swipe_index, state.swipe_count = False, "", 0, 1
        for e in state.transcript:
            e.streaming = False
        return state

    forked = adopt(source)
    forked.created_at = (
        datetime.now().astimezone().strftime("%Y-%m-%dT%H:%M:%S")
    )  # local, no offset
    forked.epoch = 0
    save(forked)
    for n in range(1, turn + 1):  # undo history, rewritten so an undo in the fork stays in the fork
        snap = load_snapshot(game, n)
        if snap is not None:
            snapshot_state = adopt(snap)
            (_dir(new_id) / f"turn-{n}.json").write_text(
                snapshot_state.model_dump_json(), encoding="utf-8"
            )
    return forked


def list_games() -> list[dict]:
    if not config.GAMES_DIR.exists():
        return []
    games = []
    for d in config.GAMES_DIR.iterdir():
        path = d / "state.json"
        if not path.exists():
            continue
        try:
            g = GameState.model_validate_json(path.read_text(encoding="utf-8"))
        except ValueError:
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
