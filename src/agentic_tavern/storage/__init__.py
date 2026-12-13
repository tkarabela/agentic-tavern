"""Persistence: plain JSON files in folders, one small store per kind of data (no database).

Each store takes its root folder when it is built (``Storage.at(paths)``), so nothing is bound at import time and
tests point a whole app at a temporary folder. Every write is atomic (``files.write_atomic``).
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING

from .cache import CardCache
from .games import GameStore
from .players import PlayerStore
from .prepared import PreparedCache
from .runs import RunDir, RunStore

if TYPE_CHECKING:
    from agentic_tavern.settings import Paths

__all__ = [
    "CardCache",
    "GameStore",
    "PlayerStore",
    "PreparedCache",
    "RunDir",
    "RunStore",
    "Storage",
]


@dataclass(frozen=True)
class Storage:
    games: GameStore
    runs: RunStore
    cache: CardCache
    players: PlayerStore
    prepared: PreparedCache  # TASK-104.1: ingestion's step 2 per card, player and opening

    @classmethod
    def at(cls, paths: Paths) -> Storage:
        cache = CardCache(paths.cache)
        return cls(
            games=GameStore(paths.games),
            runs=RunStore(paths.runs),
            cache=cache,
            players=PlayerStore(paths.players),
            # TASK-117.2: an edited step 2 is used while the step 1 it was built on is the card's
            prepared=PreparedCache(paths.cache / "prepared", step1=cache),
        )
