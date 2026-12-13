"""TASK-104.1: ingestion's step 2 (the player's integration, the director's plan, the validation) per card, player and
opening: ``cache/prepared/<card_id>/<player_key>.<greeting>.<version>.json``, one ``SessionState`` each.

``player_key`` is a hash of the player's profile, so an edited player is prepared again (a new portrait is not part of
it). ``version`` is ``prompts.PROMPT_VERSION``, as for the card cache: changed prompts make the old entries
unreachable. Step 1 (the card alone) is ``CardCache``.

TASK-117.2: step 2 as edited on the card screen is kept apart, as ``<player_key>.<greeting>.edited.json`` with a
fingerprint of the step 1 it was built on, and preferred to the versioned entry. It is used while that step 1 is the
card's (a new analysis or an edited step 1 leaves it unused), and the card's step 2 entries are all removed when its
step 1 is edited (``clear``).
"""

import hashlib
import json
import re
import time
from typing import TYPE_CHECKING, TypedDict

from agentic_tavern.models import PlayerProfile, SessionState

from .files import checked_id, read_model, write_atomic, write_model

if TYPE_CHECKING:
    from pathlib import Path

    from .cache import CardCache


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
    edited: bool  # TASK-117.2: edited on the card screen


_EDITED = re.compile(r"([0-9a-f]+)\.(\d+)\.edited\.json")


class PreparedCache:
    def __init__(
        self, root: Path, version: str | None = None, *, step1: CardCache | None = None
    ) -> None:
        """``step1``: the card cache step 2 is built on, which an edited entry is checked against (TASK-117.2;
        None: not checked)."""
        if version is None:
            from agentic_tavern.prompts import PROMPT_VERSION  # noqa: PLC0415 - the only prompts use here

            version = PROMPT_VERSION
        self.root = root
        self.version = version
        self.step1 = step1
        self._name = re.compile(rf"([0-9a-f]+)\.(\d+)\.{re.escape(version)}\.json")

    def _path(self, card_id: str, key: str, greeting: int) -> Path:
        return self.root / checked_id(card_id) / f"{checked_id(key)}.{greeting}.{self.version}.json"

    def _edited_path(self, card_id: str, key: str, greeting: int) -> Path:
        return self.root / checked_id(card_id) / f"{checked_id(key)}.{greeting}.edited.json"

    def load(self, card_id: str, key: str, greeting: int) -> SessionState | None:
        """The prepared state, as edited (TASK-117.2) when there is a usable edit; None if there is none, it is
        unreadable, or it did not finish cleanly."""
        return self.load_edited(card_id, key, greeting) or self.load_original(
            card_id, key, greeting
        )

    def load_original(self, card_id: str, key: str, greeting: int) -> SessionState | None:
        """The prepared state as ingestion made it (see ``load``)."""
        try:
            state = read_model(self._path(card_id, key, greeting), SessionState)
        except ValueError:
            return None
        return state if state is not None and usable(state) else None

    def _step1(self, card_id: str) -> str | None:
        return None if self.step1 is None else self.step1.fingerprint(card_id)

    def _read_edited(self, path: Path, card_id: str) -> SessionState | None:
        """An edited entry's state, if it reads and was built on the card's step 1 as it is now."""
        if not path.exists():
            return None
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            state = SessionState.model_validate(raw["state"])
        except ValueError, KeyError, TypeError:
            return None
        if self.step1 is not None and raw.get("step1") != self._step1(card_id):
            return None  # built on a step 1 that is no longer the card's
        return state

    def load_edited(self, card_id: str, key: str, greeting: int) -> SessionState | None:
        """TASK-117.2: the prepared state as edited on the card screen; None if not edited, unreadable, or built on
        a step 1 that is no longer the card's."""
        state = self._read_edited(self._edited_path(card_id, key, greeting), card_id)
        return state if state is not None and usable(state) else None

    def save(self, state: SessionState) -> None:
        """Keep ``state`` (only a complete one: a failed or cancelled preparation is run again next time)."""
        if usable(state):
            write_model(
                self._path(state.card_id, player_key(state.player), state.greeting), state, indent=1
            )

    def save_edited(self, state: SessionState) -> None:
        """TASK-117.2: keep ``state`` as edited, with the fingerprint of the card's step 1 it is built on."""
        payload = {
            "step1": self._step1(state.card_id),
            "edited_at": time.time(),
            "state": state.model_dump(mode="json"),
        }
        path = self._edited_path(state.card_id, player_key(state.player), state.greeting)
        write_atomic(path, json.dumps(payload, ensure_ascii=False, indent=1))

    def discard_edits(self, card_id: str, key: str, greeting: int) -> bool:
        """TASK-117.2: drop the edited state (the prepared one is used again); False if there was none."""
        path = self._edited_path(card_id, key, greeting)
        if not path.exists():
            return False
        path.unlink()
        return True

    def delete(self, card_id: str, key: str, greeting: int) -> bool:
        path = self._path(card_id, key, greeting)
        if not path.exists():
            return False
        path.unlink()
        return True

    def clear(self, card_id: str) -> int:
        """TASK-117.1: remove every step 2 entry of the card (built on a step 1 that is being replaced), of every
        prompt version, edited ones too; the number ``list`` gave."""
        listed = len(self.list(card_id))
        folder = self.root / checked_id(card_id)
        if folder.is_dir():
            for path in folder.glob("*.json"):
                path.unlink()
        return listed

    def list(self, card_id: str) -> list[PreparedListing]:
        """The card's prepared states for every player and opening, newest first; an edited one (TASK-117.2) in place
        of the one it was edited from."""
        folder = self.root / checked_id(card_id)
        if not folder.is_dir():
            return []
        found: dict[tuple[str, int], PreparedListing] = {}
        for path in folder.glob("*.json"):
            if m := self._name.fullmatch(path.name):
                try:
                    state = read_model(path, SessionState)
                except ValueError:
                    continue
                edited = False
            elif m := _EDITED.fullmatch(path.name):
                state, edited = self._read_edited(path, card_id), True
            else:
                continue
            if state is None:
                continue
            at = (m[1], int(m[2]))
            if at in found and not edited:
                continue  # the edited one is listed
            found[at] = {
                "card_id": card_id,
                "player_key": m[1],
                "player_name": state.player.name,
                "greeting": int(m[2]),
                "ok": usable(state),
                "updated": path.stat().st_mtime,
                "edited": edited,
            }
        return sorted(found.values(), key=lambda p: p["updated"], reverse=True)


def usable(state: SessionState) -> bool:
    """A game can start from it: ingested to the end, without an error."""
    return not state.error and state.arc is not None and bool(state.characters)
