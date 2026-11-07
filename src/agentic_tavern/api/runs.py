"""Ingestion runs: starting background ingestion, following its progress, and loading past runs."""

from fastapi import APIRouter, HTTPException

from .deps import CardsDep, JobsDep, PlayersDep, RunsDep
from .schemas import ErrorDetail, IngestRequest, IngestStarted, JobStatus, RunDetail, RunSummary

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


@router.get("/jobs/{job_id}")
async def get_job(job_id: str, jobs: JobsDep) -> JobStatus:
    job = jobs.get(job_id)
    if not job:
        raise HTTPException(404, "unknown job")
    return JobStatus(
        job_id=job.job_id,
        run_id=job.run_id,
        done=job.done,
        error=job.error,
        states=list(job.states.values()),
    )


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
