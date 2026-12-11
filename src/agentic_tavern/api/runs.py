"""Ingestion: runs (background ingestion of cards for a player, and past runs), TASK-104.1's preparation of one card
for a game, following a job's progress, and cancelling it (TASK-104.2)."""

from typing import TYPE_CHECKING

from fastapi import APIRouter, HTTPException

from agentic_tavern.errors import NotFoundError

from .deps import CardsDep, JobsDep, PlayersDep, RunsDep
from .schemas import (
    ErrorDetail,
    IngestRequest,
    IngestStarted,
    JobStatus,
    PrepareRequest,
    RunDetail,
    RunSummary,
)

if TYPE_CHECKING:
    from agentic_tavern.ingest_jobs import Job

router = APIRouter(prefix="/api", responses={404: {"model": ErrorDetail}})


@router.post("/ingest", responses={400: {"model": ErrorDetail}, 500: {"model": ErrorDetail}})
async def start_ingest(
    req: IngestRequest, cards: CardsDep, jobs: JobsDep, players: PlayersDep
) -> IngestStarted:
    selected = list(cards.by_id().values())
    if req.card_ids:
        selected = [c for c in selected if c.card_id in req.card_ids]
    portrait = None
    if req.player_slug:
        try:
            portrait = players.portrait(req.player_slug)
        except FileNotFoundError as err:
            raise HTTPException(400, "unknown player") from err
    # no usable planner: a SettingsError, a 500 (api.app)
    job = jobs.start(
        selected,
        req.player,
        force_refresh=req.force_refresh,
        run_id=req.run_id,
        portrait=portrait,
    )
    return IngestStarted(job_id=job.job_id, run_id=job.run_id, added_to_run=job.added_to_run)


@router.post("/prepare", responses={400: {"model": ErrorDetail}, 500: {"model": ErrorDetail}})
async def prepare(
    req: PrepareRequest, cards: CardsDep, jobs: JobsDep, players: PlayersDep
) -> JobStatus:
    """TASK-104.1: get a card ready for a game of a saved player and an opening, in the background (follow it on
    ``GET /api/jobs/{job_id}``). A step done before is taken from its cache; when both were, the job is done at once.
    Then ``POST /api/games`` with the card, the player and the opening, and no run."""
    card = cards.get(req.card_id)
    if card is None:
        raise NotFoundError(f"unknown card {req.card_id}")
    found = next((p for p in players.list() if p["slug"] == req.player), None)
    if found is None:
        raise NotFoundError("unknown player")
    if not 0 <= req.greeting < len(card.greetings):
        raise HTTPException(400, f"the card has no opening {req.greeting}")
    # no usable planner: a SettingsError, a 500 (api.app)
    job = jobs.prepare(card, found["profile"], req.greeting, force_refresh=req.force_refresh)
    return _status(job)


def _status(job: Job) -> JobStatus:
    return JobStatus(
        job_id=job.job_id,
        run_id=job.run_id,
        done=job.done,
        error=job.error,
        cancelled=job.cancelled,
        states=list(job.states.values()),
    )


@router.get("/jobs/{job_id}")
async def get_job(job_id: str, jobs: JobsDep) -> JobStatus:
    job = jobs.get(job_id)
    if not job:
        raise HTTPException(404, "unknown job")
    return _status(job)


@router.post("/jobs/{job_id}/cancel", responses={409: {"model": ErrorDetail}})
async def cancel_job(job_id: str, jobs: JobsDep) -> JobStatus:
    """TASK-104.2: stop an ingestion or a preparation. A step it had not finished is not cached."""
    return _status(jobs.cancel(job_id))


@router.get("/runs")
def list_runs(runs: RunsDep) -> list[RunSummary]:
    return [RunSummary.model_validate(r) for r in runs.list()]


@router.get("/runs/{run_id}")
def get_run(run_id: str, runs: RunsDep) -> RunDetail:
    try:
        run = runs.get(run_id)
        return RunDetail(run_id=run.run_id, player=run.player(), states=run.states())
    except FileNotFoundError as err:
        raise HTTPException(404, "unknown run") from err
