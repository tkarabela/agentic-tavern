"""Saved player identities: ``players/<slug>.json``, one PlayerProfile each, and an optional portrait
``players/<slug>.png`` (or ``.jpg`` / ``.webp``)."""

from typing import TYPE_CHECKING, TypedDict

from agentic_tavern.models import PlayerProfile

from . import portraits
from .files import checked_id, read_model, write_model

if TYPE_CHECKING:
    from pathlib import Path


class PlayerListing(TypedDict):
    slug: str
    profile: PlayerProfile
    updated: float  # file mtime
    portrait: bool


class PlayerStore:
    def __init__(self, root: Path) -> None:
        self.root = root

    def _path(self, slug: str) -> Path:
        return self.root / f"{checked_id(slug)}.json"

    def list(self) -> list[PlayerListing]:
        if not self.root.exists():
            return []
        players: list[PlayerListing] = []
        for path in self.root.glob("*.json"):
            try:
                profile = read_model(path, PlayerProfile)
            except ValueError:
                continue
            if profile is not None:
                players.append(
                    {
                        "slug": path.stem,
                        "profile": profile,
                        "updated": path.stat().st_mtime,
                        "portrait": portraits.find(self.root, path.stem) is not None,
                    }
                )
        return sorted(players, key=lambda p: p["profile"].name.lower())

    def save(self, slug: str, profile: PlayerProfile) -> None:
        """FileNotFoundError for a slug that is not a safe file name."""
        write_model(self._path(slug), profile, indent=1)

    def delete(self, slug: str) -> None:
        path = self._path(slug)
        if not path.exists():
            raise FileNotFoundError(slug)
        path.unlink()
        portraits.remove(self.root, slug)

    # --- portraits ------------------------------------------------------------------------------------------

    def _existing(self, slug: str) -> str:
        """``slug`` if such a player is saved, else FileNotFoundError."""
        if not self._path(slug).exists():
            raise FileNotFoundError(slug)
        return slug

    def portrait(self, slug: str) -> Path | None:
        """The player's portrait, if they have one (FileNotFoundError for an unknown player)."""
        return portraits.find(self.root, self._existing(slug))

    def save_portrait(self, slug: str, data: bytes) -> None:
        """FileNotFoundError for an unknown player, portraits.PortraitError for an image that is not usable."""
        portraits.write(self.root, self._existing(slug), data)

    def delete_portrait(self, slug: str) -> None:
        """FileNotFoundError for an unknown player or one without a portrait."""
        if not portraits.remove(self.root, self._existing(slug)):
            raise FileNotFoundError(slug)
