"""Game persistence: games/<game_id>/state.json plus per-turn snapshots for undo."""

import re
from pathlib import Path

from ..config import GAMES_DIR
from .models import GameState

_ID = re.compile(r"[\w-]+")


def _dir(game_id: str) -> Path:
    if not _ID.fullmatch(game_id):
        raise FileNotFoundError(game_id)
    return GAMES_DIR / game_id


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


def list_games() -> list[dict]:
    if not GAMES_DIR.exists():
        return []
    games = []
    for d in GAMES_DIR.iterdir():
        path = d / "state.json"
        if not path.exists():
            continue
        try:
            g = GameState.model_validate_json(path.read_text(encoding="utf-8"))
        except ValueError:
            continue
        games.append({"game_id": g.game_id, "title": g.title, "card_id": g.card_id, "player_name": g.player.name,
                      "turn": g.turn, "created_at": g.created_at, "updated": path.stat().st_mtime})
    return sorted(games, key=lambda g: g["updated"], reverse=True)
