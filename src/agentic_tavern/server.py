"""FastAPI app: card listing, background ingestion jobs, past runs, game API, static GUI."""

import asyncio
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .cards import NormalizedCard, load_cards
from .config import DATA_DIR, load_llm_config
from .game.routes import router as game_router
from .ingest import ingest_all, list_runs, load_run, new_run_id, new_session, start_run
from .llm import LLMClient
from .models import PlayerProfile, SessionState

STATIC_DIR = Path(__file__).parent / "static"

app = FastAPI(title="Agentic Tavern")
app.include_router(game_router)


@dataclass
class Job:
    job_id: str
    run_id: str
    states: dict[str, SessionState]
    done: bool = False
    error: str | None = None
    task: asyncio.Task | None = field(default=None, repr=False)


_jobs: dict[str, Job] = {}


def _cards() -> dict[str, NormalizedCard]:
    cards, _ = load_cards(DATA_DIR)
    return {c.card_id: c for c in cards}


def _card_or_404(card_id: str) -> NormalizedCard:
    card = _cards().get(card_id)
    if not card:
        raise HTTPException(404, f"unknown card {card_id}")
    return card


@app.get("/api/cards")
def list_cards():
    cards, errors = load_cards(DATA_DIR)
    return {
        "cards": [
            {"card_id": c.card_id, "name": c.name, "source_file": c.source_file, "spec": c.spec,
             "tags": c.tags, "total_chars": c.total_chars(), "avatar": c.source_file.lower().endswith(".png")}
            for c in cards
        ],
        "errors": errors,
    }


@app.get("/api/cards/{card_id}")
def get_card(card_id: str):
    card = _card_or_404(card_id)
    return card.model_dump() | {"char_counts": card.char_counts()}


@app.get("/api/cards/{card_id}/avatar")
def card_avatar(card_id: str):
    card = _card_or_404(card_id)
    path = DATA_DIR / card.source_file
    if path.suffix.lower() != ".png":
        raise HTTPException(404, "card has no image")
    return FileResponse(path, media_type="image/png")


class IngestRequest(BaseModel):
    player: PlayerProfile
    card_ids: list[str] | None = None
    force_refresh: bool = False


@app.post("/api/ingest")
async def start_ingest(req: IngestRequest):
    try:
        llm = LLMClient(load_llm_config())
    except RuntimeError as exc:
        raise HTTPException(500, str(exc))
    cards = list(_cards().values())
    if req.card_ids:
        cards = [c for c in cards if c.card_id in req.card_ids]
    if not cards:
        raise HTTPException(400, "no cards to ingest")

    run_id = new_run_id()
    run_dir = start_run(req.player, run_id)
    job = Job(job_id=uuid.uuid4().hex[:12], run_id=run_id,
              states={c.card_id: new_session(c, req.player, run_id) for c in cards})

    async def run() -> None:
        try:
            await ingest_all(cards, job.states, llm, force_refresh=req.force_refresh, run_dir=run_dir)
        except Exception as exc:  # per-card errors are captured in state; this is a safety net
            job.error = f"{type(exc).__name__}: {exc}"
        finally:
            job.done = True

    job.task = asyncio.create_task(run())
    _jobs[job.job_id] = job
    return {"job_id": job.job_id, "run_id": run_id}


@app.get("/api/jobs/{job_id}")
def job_status(job_id: str):
    job = _jobs.get(job_id)
    if not job:
        raise HTTPException(404, "unknown job")
    return {"job_id": job.job_id, "run_id": job.run_id, "done": job.done, "error": job.error,
            "states": list(job.states.values())}


@app.get("/api/runs")
def runs():
    return list_runs()


@app.get("/api/runs/{run_id}")
def run_detail(run_id: str):
    try:
        return load_run(run_id)
    except FileNotFoundError:
        raise HTTPException(404, "unknown run")


@app.get("/")
def index():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/play")
def play():
    return FileResponse(STATIC_DIR / "play.html")


app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
