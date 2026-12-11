"""TASK-104.1: ingestion's step 2 (the player's integration, the director's plan, the validation) per card, player and
opening: ``cache/prepared/<card_id>/<player_key>.<greeting>.<version>.json``, one ``SessionState`` each.

``player_key`` is a hash of the player's profile, so an edited player is prepared again (a new portrait is not part of
it). ``version`` is ``prompts.PROMPT_VERSION``, as for the card cache: changed prompts make the old entries
unreachable. Step 1 (the card alone) is ``CardCache``.
"""

import hashlib
import json
import re
from typing import TYPE_CHECKING, TypedDict

from agentic_tavern.models import PlayerProfile, SessionState

from .files import checked_id, read_model, write_model

if TYPE_CHECKING:
    from pathlib import Path


def player_key(player: PlayerProfile) -> str:
    """A short hash of the profile's fields, each stripped (what the prompts read of the player)."""
    fields = {k: v.strip() if isinstance(v, str) else v for k, v in player.model_dump().items()}
    return hashlib.sha256(json.dumps(fields, sort_keys=True).encode("utf-8")).hexdigest()[:12]


class PreparedListing(TypedDict):
    card_id: str
    player_key: str
    player_name: str
    greeting: int
    ok: bool  # complete, without an error
    updated: float  # file mtime


class PreparedCache:
    def __init__(self, root: Path, version: str | None = None) -> None:
        if version is None:
            from agentic_tavern.prompts import PROMPT_VERSION  # noqa: PLC0415 - the only prompts use here

            version = PROMPT_VERSION
        self.root = root
        self.version = version
        self._name = re.compile(rf"([0-9a-f]+)\.(\d+)\.{re.escape(version)}\.json")

    def _path(self, card_id: str, key: str, greeting: int) -> Path:
        return self.root / checked_id(card_id) / f"{checked_id(key)}.{greeting}.{self.version}.json"

    def load(self, card_id: str, key: str, greeting: int) -> SessionState | None:
        """The prepared state; None if there is none, it is unreadable, or it did not finish cleanly."""
        try:
            state = read_model(self._path(card_id, key, greeting), SessionState)
        except ValueError:
            return None
        return state if state is not None and usable(state) else None

    def save(self, state: SessionState) -> None:
        """Keep ``state`` (only a complete one: a failed or cancelled preparation is run again next time)."""
        if usable(state):
            write_model(
                self._path(state.card_id, player_key(state.player), state.greeting), state, indent=1
            )

    def delete(self, card_id: str, key: str, greeting: int) -> bool:
        path = self._path(card_id, key, greeting)
        if not path.exists():
            return False
        path.unlink()
        return True

    def list(self, card_id: str) -> list[PreparedListing]:
        """The card's prepared states for every player and opening, newest first."""
        folder = self.root / checked_id(card_id)
        if not folder.is_dir():
            return []
        found: list[PreparedListing] = []
        for path in folder.glob("*.json"):
            m = self._name.fullmatch(path.name)
            if not m:
                continue
            try:
                state = read_model(path, SessionState)
            except ValueError:
                continue
            if state is None:
                continue
            found.append(
                {
                    "card_id": card_id,
                    "player_key": m[1],
                    "player_name": state.player.name,
                    "greeting": int(m[2]),
                    "ok": usable(state),
                    "updated": path.stat().st_mtime,
                }
            )
        return sorted(found, key=lambda p: p["updated"], reverse=True)


def usable(state: SessionState) -> bool:
    """A game can start from it: ingested to the end, without an error."""
    return not state.error and state.arc is not None and bool(state.characters)
