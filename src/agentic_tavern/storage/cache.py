"""The player-independent ingestion stages (analyze, characters) per card: ``cache/<card_id>.<version>.json``.

``version`` is ``prompts.PROMPT_VERSION``: changed prompts make the old entries unreachable.

TASK-117.1: step 1 as edited on the card screen is kept apart, as ``cache/<card_id>.edited.json`` with the prompt
version it was made on, and preferred to the versioned entry: a new prompt version does not drop it. One that no
longer reads as the models is reported (``edits``), and the versioned entry is used.
"""

import hashlib
import json
import time
from typing import TYPE_CHECKING, Any, TypedDict

from agentic_tavern.llm.trace import LLMCall
from agentic_tavern.models import CardAnalysis, CharacterRecord, IngestStage

from .files import checked_id, write_atomic

if TYPE_CHECKING:
    from pathlib import Path

CACHED_STAGES = (IngestStage.ANALYZE, IngestStage.CHARACTERS)

type Step1 = tuple[CardAnalysis, list[CharacterRecord], list[LLMCall]]


class StepEdits(TypedDict):
    """TASK-117: an edited step's record: when, on which prompt version, and why it is not used ("": it is)."""

    prompt_version: str
    edited_at: float
    problem: str


def _parse(raw: dict[str, Any]) -> Step1:
    """A cache entry's stages, their calls marked ``cached``; ValueError or KeyError if it does not read."""
    analysis = CardAnalysis.model_validate(raw["analysis"])
    characters = [CharacterRecord.model_validate(c) for c in raw["characters"]]
    trace = [LLMCall.model_validate(t).model_copy(update={"cached": True}) for t in raw["trace"]]
    return analysis, characters, trace


def _payload(
    analysis: CardAnalysis, characters: list[CharacterRecord], trace: list[LLMCall]
) -> dict[str, Any]:
    return {
        "analysis": analysis.model_dump(),
        "characters": [c.model_dump() for c in characters],
        "trace": [t.model_dump() for t in trace if t.stage in CACHED_STAGES],
    }


def _read(path: Path) -> Step1 | None:
    if not path.exists():
        return None
    try:
        return _parse(json.loads(path.read_text(encoding="utf-8")))
    except ValueError, KeyError:
        return None


class CardCache:
    def __init__(self, root: Path, version: str | None = None) -> None:
        if version is None:
            from agentic_tavern.prompts import PROMPT_VERSION  # noqa: PLC0415 - the only prompts use here

            version = PROMPT_VERSION
        self.root = root
        self.version = version

    def _path(self, card_id: str) -> Path:
        return self.root / f"{checked_id(card_id)}.{self.version}.json"

    def _edited_path(self, card_id: str) -> Path:
        return self.root / f"{checked_id(card_id)}.edited.json"

    def load(self, card_id: str) -> Step1 | None:
        """Step 1 as edited (TASK-117.1) when there is a readable edit, else as cached, its calls marked ``cached``;
        None if neither is there."""
        return self.load_edited(card_id) or self.load_original(card_id)

    def load_original(self, card_id: str) -> Step1 | None:
        """The cached stages as ingestion made them; None if absent or unreadable."""
        return _read(self._path(card_id))

    def load_edited(self, card_id: str) -> Step1 | None:
        """TASK-117.1: step 1 as edited on the card screen; None if not edited, or if the edit no longer reads."""
        return _read(self._edited_path(card_id))

    def edits(self, card_id: str) -> StepEdits | None:
        """TASK-117.1: the card's edited step 1, if there is one: when, on which prompt version, and ``problem``
        when it no longer reads as the models (``load`` then gives the versioned entry)."""
        path = self._edited_path(card_id)
        if not path.exists():
            return None
        edits: StepEdits = {"prompt_version": "", "edited_at": 0.0, "problem": ""}
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            edits["prompt_version"] = str(raw.get("prompt_version", ""))
            edits["edited_at"] = float(raw.get("edited_at", 0.0))
            _parse(raw)
        except (ValueError, AttributeError) as err:  # not JSON, or a pydantic ValidationError
            edits["problem"] = str(err)
        except KeyError as err:
            edits["problem"] = f"{err} is missing"
        return edits

    def fingerprint(self, card_id: str) -> str | None:
        """TASK-117.2: a hash of step 1 as ``load`` gives it (what step 2 is built on); None while there is none."""
        loaded = self.load(card_id)
        if loaded is None:
            return None
        analysis, characters, _ = loaded
        text = json.dumps(
            [analysis.model_dump(mode="json"), [c.model_dump(mode="json") for c in characters]],
            sort_keys=True,
        )
        return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]

    def save(
        self,
        card_id: str,
        analysis: CardAnalysis,
        characters: list[CharacterRecord],
        trace: list[LLMCall],
    ) -> None:
        payload = _payload(analysis, characters, trace)
        write_atomic(self._path(card_id), json.dumps(payload, ensure_ascii=False, indent=1))

    def save_edited(
        self,
        card_id: str,
        analysis: CardAnalysis,
        characters: list[CharacterRecord],
        trace: list[LLMCall],
    ) -> None:
        """TASK-117.1: keep an edited step 1, with the prompt version it was made on (``trace``: the calls that made
        what it was edited from)."""
        payload = {"prompt_version": self.version, "edited_at": time.time()} | _payload(
            analysis, characters, [t.model_copy(update={"cached": False}) for t in trace]
        )
        write_atomic(self._edited_path(card_id), json.dumps(payload, ensure_ascii=False, indent=1))

    def discard_edits(self, card_id: str) -> bool:
        """TASK-117.1: drop the edited step 1 (the versioned entry is used again); False if there was none."""
        path = self._edited_path(card_id)
        if not path.exists():
            return False
        path.unlink()
        return True
