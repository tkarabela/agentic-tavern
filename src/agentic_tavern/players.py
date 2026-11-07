"""Saved player identities: players/<slug>.json, one PlayerProfile each."""

import re
from typing import TYPE_CHECKING

from . import config
from .models import PlayerProfile

if TYPE_CHECKING:
    from pathlib import Path

_SLUG = re.compile(r"[\w-]+")


def slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "player"


def _path(slug: str) -> Path:
    if not _SLUG.fullmatch(slug):
        raise FileNotFoundError(slug)
    return config.PLAYERS_DIR / f"{slug}.json"


def list_players() -> list[dict]:
    if not config.PLAYERS_DIR.exists():
        return []
    players = []
    for path in config.PLAYERS_DIR.glob("*.json"):
        try:
            profile = PlayerProfile.model_validate_json(path.read_text(encoding="utf-8"))
        except ValueError:
            continue
        players.append({"slug": path.stem, "profile": profile, "updated": path.stat().st_mtime})
    return sorted(players, key=lambda p: p["profile"].name.lower())


def save_player(slug: str, profile: PlayerProfile) -> None:
    path = _path(slug)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(profile.model_dump_json(indent=1), encoding="utf-8")


def delete_player(slug: str) -> None:
    path = _path(slug)
    if not path.exists():
        raise FileNotFoundError(slug)
    path.unlink()
