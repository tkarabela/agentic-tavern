"""What the engine needs besides the game state: the models, the settings, and a place for prepared openings."""

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from agentic_tavern.llm.models import Models
from agentic_tavern.models import SessionState
from agentic_tavern.settings import Settings

if TYPE_CHECKING:
    from pathlib import Path

    from agentic_tavern.llm.client import LLMClient
    from agentic_tavern.settings import FactsSettings, GameSettings, MemorySettings, NlpSettings


def _discard(_state: SessionState) -> None:
    pass


@dataclass(frozen=True)
class TurnContext:
    models: Models
    settings: Settings
    # keeps an alternate opening prepared for a game (in its run, so later games of that opening reuse it)
    keep_opening: Callable[[SessionState], None] = field(default=_discard)

    @property
    def planner(self) -> LLMClient:
        return self.models.planner

    @property
    def writer(self) -> LLMClient:
        return self.models.writer

    @property
    def game(self) -> GameSettings:
        return self.settings.game

    @property
    def nlp(self) -> NlpSettings:
        return self.settings.nlp

    @property
    def memory(self) -> MemorySettings:
        return self.settings.memory

    @property
    def facts(self) -> FactsSettings:
        return self.settings.facts

    @property
    def cache_dir(self) -> Path:
        return self.settings.paths.cache
