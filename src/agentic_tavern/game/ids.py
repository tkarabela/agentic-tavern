"""Character ids from what the models write: an id, a full or first name, or the player under any of their names."""

from typing import TYPE_CHECKING

from agentic_tavern.models import PLAYER_ID

if TYPE_CHECKING:
    from .state import GameState


def resolve_one(game: GameState, raw: str, *, allow_player: bool = True) -> str | None:
    key = (raw or "").strip().lower()
    if not key:
        return None
    if key in (PLAYER_ID, game.player.name.lower(), "user", "{{user}}"):
        return PLAYER_ID if allow_player else None
    for c in game.base.characters:
        first_name = c.name.lower().split()[0] if c.name.strip() else c.id
        if key in (c.id, c.name.lower(), first_name):
            return c.id
    return None


def resolve(game: GameState, ids: list[str], *, allow_player: bool = True) -> list[str]:
    out = []
    for raw in ids:
        cid = resolve_one(game, raw, allow_player=allow_player)
        if cid and cid not in out:
            out.append(cid)
    return out
