"""Background ingestion jobs started from the GUI, polled for progress until done (kept in memory)."""

import asyncio
import uuid
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from . import ingest
from .errors import InvalidRequestError
from .models import SessionState

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable
    from pathlib import Path

    from .cards import NormalizedCard
    from .llm.client import LLMClient
    from .models import PlayerProfile
    from .storage import CardCache, RunDir, RunStore

    type Runner = Callable[..., Awaitable[None]]


@dataclass
class Job:
    job_id: str
    run_id: str
    states: dict[str, SessionState]
    added_to_run: bool = False
    done: bool = False
    error: str | None = None
    task: asyncio.Task | None = field(default=None, repr=False)


class IngestJobs:
    def __init__(
        self,
        runs: RunStore,
        cache: CardCache,
        planner: Callable[[], LLMClient],
        runner: Runner = ingest.ingest_all,
    ) -> None:
        self.runs = runs
        self.cache = cache
        self.planner = planner  # raises settings.SettingsError when no planner is configured
        self.runner = runner
        self._jobs: dict[str, Job] = {}

    def get(self, job_id: str) -> Job | None:
        return self._jobs.get(job_id)

    def start(
        self,
        cards: list[NormalizedCard],
        player: PlayerProfile,
        *,
        force_refresh: bool = False,
        run_id: str | None = None,
        portrait: Path | None = None,
    ) -> Job:
        """Ingest ``cards`` in the background, into run ``run_id`` if it was ingested for the same player.

        ``portrait``: the player's portrait image, copied into the run (games started from it show it).
        """
        llm = self.planner()
        if not cards:
            raise InvalidRequestError("no cards to ingest")
        existing = run_id is not None and self.runs.player(run_id) == player
        target: RunDir = (
            self.runs.get(run_id) if run_id is not None and existing else self.runs.start(player)
        )
        target.set_portrait(portrait)
        job = Job(
            job_id=uuid.uuid4().hex[:12],
            run_id=target.run_id,
            states={c.card_id: ingest.new_session(c, player, target.run_id) for c in cards},
            added_to_run=existing,
        )

        async def run() -> None:
            try:
                await self.runner(
                    cards,
                    job.states,
                    llm,
                    force_refresh=force_refresh,
                    run=target,
                    cache=self.cache,
                )
            except Exception as exc:  # noqa: BLE001 - per-card errors are captured in state; this is a safety net
                job.error = f"{type(exc).__name__}: {exc}"
            finally:
                job.done = True

        job.task = asyncio.create_task(run())
        self._jobs[job.job_id] = job
        return job
