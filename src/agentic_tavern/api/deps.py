"""The services behind the API, held on ``app.state`` and handed to handlers through FastAPI dependencies.

Tests build the app with their own ``Services`` (settings over a temporary folder, fake models, fake ingestion)
instead of patching module globals.
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING, Annotated

from fastapi import Depends, Request

from agentic_tavern import defaults
from agentic_tavern.cards import CardLibrary
from agentic_tavern.game.sessions import GameSessions
from agentic_tavern.ingest_jobs import IngestJobs
from agentic_tavern.llm.models import Models, ModelsProvider
from agentic_tavern.settings import Paths, Settings, SettingsSource
from agentic_tavern.storage import GameStore, PlayerStore, RunStore, Storage

if TYPE_CHECKING:
    from agentic_tavern.ingest_jobs import Runner
    from agentic_tavern.llm.client import LLMClient


@dataclass
class Services:
    settings: SettingsSource
    storage: Storage
    cards: CardLibrary
    models: ModelsProvider
    games: GameSessions
    jobs: IngestJobs

    @property
    def paths(self) -> Paths:
        return self.settings.paths

    @classmethod
    def create(
        cls,
        settings: SettingsSource | None = None,
        *,
        models: Models | None = None,
        cards: CardLibrary | None = None,
        ingest: Runner | None = None,
    ) -> Services:
        """``models``: fixed clients instead of the configured ones; ``ingest``: a stand-in for the pipeline."""
        settings = settings or SettingsSource()
        defaults.seed(settings.paths)
        storage = Storage.at(settings.paths)
        cards = cards or CardLibrary(settings.paths.cards)
        provider = ModelsProvider(settings, fixed=models)

        def planner() -> LLMClient:
            return provider.get().planner

        jobs = IngestJobs(storage.runs, storage.cache, planner, prepared=storage.prepared)
        if ingest is not None:
            jobs.runner = ingest
        return cls(
            settings=settings,
            storage=storage,
            cards=cards,
            models=provider,
            games=GameSessions(cards, storage, settings, provider),
            jobs=jobs,
        )

    @classmethod
    def under(
        cls,
        paths: Paths,
        *,
        models: Models | None = None,
        cards: CardLibrary | None = None,
        ingest: Runner | None = None,
    ) -> Services:
        """Services over ``paths`` with default settings (tests)."""
        settings = SettingsSource(fixed=Settings(paths=paths))
        return cls.create(settings, models=models, cards=cards, ingest=ingest)


# Dependencies are async so they run on the event loop, like the handlers (sync ones would run in a thread).


async def get_services(request: Request) -> Services:
    return request.app.state.services


ServicesDep = Annotated[Services, Depends(get_services)]


async def get_models(services: ServicesDep) -> Models:
    return services.models.get()  # a SettingsError becomes a 500 (api.app)


async def get_cards(services: ServicesDep) -> CardLibrary:
    return services.cards


async def get_games(services: ServicesDep) -> GameSessions:
    return services.games


async def get_jobs(services: ServicesDep) -> IngestJobs:
    return services.jobs


async def get_game_store(services: ServicesDep) -> GameStore:
    return services.storage.games


async def get_runs(services: ServicesDep) -> RunStore:
    return services.storage.runs


async def get_players(services: ServicesDep) -> PlayerStore:
    return services.storage.players


ModelsDep = Annotated[Models, Depends(get_models)]
CardsDep = Annotated[CardLibrary, Depends(get_cards)]
GamesDep = Annotated[GameSessions, Depends(get_games)]
JobsDep = Annotated[IngestJobs, Depends(get_jobs)]
GameStoreDep = Annotated[GameStore, Depends(get_game_store)]
RunsDep = Annotated[RunStore, Depends(get_runs)]
PlayersDep = Annotated[PlayerStore, Depends(get_players)]
