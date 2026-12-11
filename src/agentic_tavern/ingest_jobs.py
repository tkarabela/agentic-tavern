"""Background ingestion jobs started from the GUI, polled for progress until done (kept in memory).

Two kinds: an ingestion run (``start``: cards into a run, as the harness and the CLI work) and TASK-104.1's
preparation of one card for one player and opening (``prepare``: both steps, each from its cache when there). Either
can be cancelled (TASK-104.2).
"""

import asyncio
import uuid
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from . import ingest
from .errors import ConflictError, InvalidRequestError, NotFoundError
from .models import SessionState
from .storage.prepared import player_key

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Coroutine
    from pathlib import Path

    from .cards import NormalizedCard
    from .llm.client import LLMClient
    from .models import PlayerProfile
    from .storage import CardCache, PreparedCache, RunDir, RunStore

    type Runner = Callable[..., Awaitable[None]]
    type Preparer = Callable[..., Coroutine[object, object, SessionState]]


@dataclass
class Job:
    job_id: str
    run_id: str
    states: dict[str, SessionState]
    added_to_run: bool = False
    done: bool = False
    error: str | None = None
    cancelled: bool = False
    key: tuple[str, str, int] | None = None  # a preparation's card, player key and opening
    task: asyncio.Task | None = field(default=None, repr=False)


class IngestJobs:
    def __init__(
        self,
        runs: RunStore,
        cache: CardCache,
        planner: Callable[[], LLMClient],
        runner: Runner = ingest.ingest_all,
        prepared: PreparedCache | None = None,
        preparer: Preparer = ingest.prepare_card,
    ) -> None:
        self.runs = runs
        self.cache = cache
        self.prepared = prepared
        self.planner = planner  # raises settings.SettingsError when no planner is configured
        self.runner = runner
        self.preparer = preparer
        self._jobs: dict[str, Job] = {}
        self._preparing: dict[tuple[str, str, int], Job] = {}

    def get(self, job_id: str) -> Job | None:
        return self._jobs.get(job_id)

    def _launch(self, job: Job, work: Awaitable[object]) -> Job:
        async def run() -> None:
            try:
                await work
            except asyncio.CancelledError:
                job.cancelled, job.error = True, "cancelled"
                task = asyncio.current_task()
                if task is not None:
                    task.uncancel()  # the job is over; it ends normally
            except Exception as exc:  # noqa: BLE001 - per-card errors are captured in state; this is a safety net
                job.error = f"{type(exc).__name__}: {exc}"
            finally:
                job.done = True
                if job.key is not None and self._preparing.get(job.key) is job:
                    del self._preparing[job.key]

        job.task = asyncio.create_task(run())
        self._jobs[job.job_id] = job
        return job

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
        return self._launch(
            job,
            self.runner(
                cards,
                job.states,
                llm,
                force_refresh=force_refresh,
                run=target,
                cache=self.cache,
            ),
        )

    def prepare(
        self,
        card: NormalizedCard,
        player: PlayerProfile,
        greeting: int = 0,
        *,
        force_refresh: bool = False,
    ) -> Job:
        """TASK-104.1: prepare ``card`` for ``player`` and opening ``greeting`` in the background (both steps, each
        from its cache when there). A preparation of the same card, player and opening that is still running is
        joined rather than started again."""
        key = (card.card_id, player_key(player), greeting)
        running = self._preparing.get(key)
        if running is not None and not running.done:
            return running
        llm = self.planner()
        state = ingest.new_session(card, player, "", greeting)
        job = Job(job_id=uuid.uuid4().hex[:12], run_id="", states={card.card_id: state}, key=key)
        self._preparing[key] = job
        return self._launch(
            job,
            self.preparer(
                state,
                card,
                llm,
                cache=self.cache,
                prepared=self.prepared,
                force_refresh=force_refresh,
            ),
        )

    def cancel(self, job_id: str) -> Job:
        """TASK-104.2: stop a running job. What it had not finished is not kept (a run keeps the cards it saved)."""
        job = self._jobs.get(job_id)
        if job is None:
            raise NotFoundError("unknown job")
        if job.done or job.task is None:
            raise ConflictError("the job has already finished")
        job.task.cancel()
        return job
