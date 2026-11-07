"""FastAPI app: card listing, background ingestion jobs, past runs, game API, static GUI."""

import asyncio
import hashlib
import re
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import players
from .cards import NormalizedCard, load_cards
from .config import DATA_DIR, load_llm_config
from .game import routes as game_routes
from .game.routes import router as game_router
from .ingest import (
    ingest_all,
    list_runs,
    load_run,
    new_run_id,
    new_session,
    run_dir_of,
    run_player,
    start_run,
)
from .llm import LLMClient
from .models import PlayerProfile, SessionState

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

type JSONDict = dict[str, object]

STATIC_DIR = Path(__file__).parent / "static"

app = FastAPI(title="Agentic Tavern")
app.include_router(game_router)


@app.middleware("http")
async def revalidate_gui(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    """Make browsers revalidate the GUI on every load.

    Without Cache-Control, browsers cache static files heuristically (often for hours), so after an upgrade an
    old play.js kept running against the new API: step rows rendered, prose bubbles (a new entry kind) did not.
    With no-cache the browser still keeps its copy but asks first; the ETag makes an unchanged file a cheap 304.
    """
    response = await call_next(request)
    path = request.url.path
    if path in ("/", "/play") or path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-cache"
    return response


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
def list_cards() -> JSONDict:
    cards, errors = load_cards(DATA_DIR)
    return {
        "cards": [
            {
                "card_id": c.card_id,
                "name": c.name,
                "source_file": c.source_file,
                "spec": c.spec,
                "tags": c.tags,
                "total_chars": c.total_chars(),
                "avatar": c.source_file.lower().endswith(".png"),
                "greetings": len(c.greetings),
            }
            for c in cards
        ],
        "errors": errors,
    }


@app.get("/api/models/status")
async def models_status(refresh: bool = False) -> JSONDict:  # noqa: FBT001, FBT002 - a query flag
    """Are the planner and writer endpoints online and accepting our credentials? (cached for a few seconds)"""
    models = game_routes.models_client()  # looked up at call time: tests replace it
    return {"roles": await models.status(refresh=refresh), "models": models.describe()}


@app.get("/api/cards/{card_id}")
def get_card(card_id: str) -> JSONDict:
    card = _card_or_404(card_id)
    return card.model_dump() | {"char_counts": card.char_counts()}


@app.get("/api/cards/{card_id}/avatar")
def card_avatar(card_id: str) -> FileResponse:
    card = _card_or_404(card_id)
    path = DATA_DIR / card.source_file
    if path.suffix.lower() != ".png":
        raise HTTPException(404, "card has no image")
    return FileResponse(path, media_type="image/png")


class IngestRequest(BaseModel):
    player: PlayerProfile
    card_ids: list[str] | None = None
    force_refresh: bool = False
    run_id: str | None = (
        None  # add to this run if it was ingested for the same player; else a new run starts
    )


@app.post("/api/ingest")
async def start_ingest(req: IngestRequest) -> JSONDict:
    try:
        llm = LLMClient(load_llm_config())
    except RuntimeError as exc:
        raise HTTPException(500, str(exc)) from exc
    cards = list(_cards().values())
    if req.card_ids:
        cards = [c for c in cards if c.card_id in req.card_ids]
    if not cards:
        raise HTTPException(400, "no cards to ingest")

    existing = req.run_id is not None and run_player(req.run_id) == req.player
    if req.run_id is not None and existing:
        run_id = req.run_id
        run_dir = run_dir_of(run_id)
    else:
        run_id = new_run_id()
        run_dir = start_run(req.player, run_id)
    job = Job(
        job_id=uuid.uuid4().hex[:12],
        run_id=run_id,
        states={c.card_id: new_session(c, req.player, run_id) for c in cards},
    )

    async def run() -> None:
        try:
            await ingest_all(
                cards, job.states, llm, force_refresh=req.force_refresh, run_dir=run_dir
            )
        except Exception as exc:  # noqa: BLE001 - per-card errors are captured in state; this is a safety net
            job.error = f"{type(exc).__name__}: {exc}"
        finally:
            job.done = True

    job.task = asyncio.create_task(run())
    _jobs[job.job_id] = job
    return {"job_id": job.job_id, "run_id": run_id, "added_to_run": existing}


@app.get("/api/jobs/{job_id}")
def job_status(job_id: str) -> JSONDict:
    job = _jobs.get(job_id)
    if not job:
        raise HTTPException(404, "unknown job")
    return {
        "job_id": job.job_id,
        "run_id": job.run_id,
        "done": job.done,
        "error": job.error,
        "states": list(job.states.values()),
    }


@app.get("/api/runs")
def runs() -> list[dict]:
    return list_runs()


# --- saved player identities ------------------------------------------------------


@app.get("/api/players")
def get_players() -> list[dict]:
    return players.list_players()


@app.put("/api/players/{slug}")
def put_player(slug: str, profile: PlayerProfile) -> dict[str, str]:
    try:
        players.save_player(slug, profile)
    except FileNotFoundError as err:
        raise HTTPException(400, "invalid player id") from err
    return {"slug": slug}


@app.delete("/api/players/{slug}")
def delete_player(slug: str) -> dict[str, str]:
    try:
        players.delete_player(slug)
    except FileNotFoundError as err:
        raise HTTPException(404, "unknown player") from err
    return {"deleted": slug}


@app.get("/api/runs/{run_id}")
def run_detail(run_id: str) -> dict:
    try:
        return load_run(run_id)
    except FileNotFoundError as err:
        raise HTTPException(404, "unknown run") from err


_ASSET = re.compile(r'(/static/[\w./-]+\.(?:js|css))"')


def _page(name: str) -> HTMLResponse:
    """Serve a GUI page with content-hashed asset URLs (``/static/play.js?v=1a2b3c4d``).

    A changed asset gets a new URL, so no browser cache - not even one filled before the no-cache header
    existed - can keep running an outdated script against a newer API.
    """
    html = (STATIC_DIR / name).read_text(encoding="utf-8")

    def versioned(m: re.Match) -> str:
        file = STATIC_DIR / m.group(1).removeprefix("/static/")
        digest = hashlib.sha256(file.read_bytes()).hexdigest()[:10] if file.exists() else "missing"
        return f'{m.group(1)}?v={digest}"'

    return HTMLResponse(_ASSET.sub(versioned, html))


@app.get("/")
def index() -> HTMLResponse:
    return _page("index.html")


@app.get("/play")
def play() -> HTMLResponse:
    return _page("play.html")


app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
