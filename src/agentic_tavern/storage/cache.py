"""The player-independent ingestion stages (analyze, characters) per card: ``cache/<card_id>.<version>.json``.

``version`` is ``prompts.PROMPT_VERSION``: changed prompts make the old entries unreachable.
"""

import json
from typing import TYPE_CHECKING

from agentic_tavern.llm.trace import LLMCall
from agentic_tavern.models import CardAnalysis, CharacterRecord, IngestStage

from .files import checked_id, write_atomic

if TYPE_CHECKING:
    from pathlib import Path

CACHED_STAGES = (IngestStage.ANALYZE, IngestStage.CHARACTERS)


class CardCache:
    def __init__(self, root: Path, version: str | None = None) -> None:
        if version is None:
            from agentic_tavern.prompts import PROMPT_VERSION  # noqa: PLC0415 - the only prompts use here

            version = PROMPT_VERSION
        self.root = root
        self.version = version

    def _path(self, card_id: str) -> Path:
        return self.root / f"{checked_id(card_id)}.{self.version}.json"

    def load(
        self, card_id: str
    ) -> tuple[CardAnalysis, list[CharacterRecord], list[LLMCall]] | None:
        """The cached stages, their calls marked ``cached``; None if absent or unreadable."""
        path = self._path(card_id)
        if not path.exists():
            return None
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            analysis = CardAnalysis.model_validate(raw["analysis"])
            characters = [CharacterRecord.model_validate(c) for c in raw["characters"]]
            trace = [
                LLMCall.model_validate(t).model_copy(update={"cached": True}) for t in raw["trace"]
            ]
        except ValueError, KeyError:
            return None
        return analysis, characters, trace

    def save(
        self,
        card_id: str,
        analysis: CardAnalysis,
        characters: list[CharacterRecord],
        trace: list[LLMCall],
    ) -> None:
        payload = {
            "analysis": analysis.model_dump(),
            "characters": [c.model_dump() for c in characters],
            "trace": [t.model_dump() for t in trace if t.stage in CACHED_STAGES],
        }
        write_atomic(self._path(card_id), json.dumps(payload, ensure_ascii=False, indent=1))
