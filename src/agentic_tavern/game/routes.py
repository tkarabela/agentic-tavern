"""Game API. Handlers are ``async`` so they run on the event loop and never see a half-mutated state."""

import asyncio

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from ..cards import load_cards
from ..config import DATA_DIR, load_models
from ..ingest import load_run
from ..llm import Models
from . import engine, store
from .models import GameState

router = APIRouter(prefix="/api/games")

_games: dict[str, GameState] = {}
_tasks: set[asyncio.Task] = set()
_models: Models | None = None


def _client() -> Models:
    global _models
    if _models is None:
        try:
            _models = Models.from_configs(load_models())
        except RuntimeError as exc:
            raise HTTPException(500, str(exc))
    return _models


def _get(game_id: str) -> GameState:
    if game_id in _games:
        return _games[game_id]
    try:
        game = store.load(game_id)
    except FileNotFoundError:
        raise HTTPException(404, "unknown game")
    if game.busy:  # the server stopped mid-turn
        game.busy = False
        for e in game.transcript:
            e.streaming = False
            if e.step and e.step.status == "running":
                e.step.status = "error"
                e.step.summary = "interrupted (server restarted)"
        engine.add_system(game, "The previous turn was interrupted. Use Undo to roll it back.")
    _games[game_id] = game
    return game


def _spawn(game: GameState, coro) -> None:
    async def run() -> None:
        try:
            await coro
        except Exception as exc:
            engine.add_system(game, f"Turn failed: {type(exc).__name__}: {exc}"[:1000])
        finally:
            game.busy = False
            game.current_step = ""
            game.seq += 1
            store.save(game)

    game.busy = True
    task = asyncio.create_task(run())
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


class NewGame(BaseModel):
    run_id: str
    card_id: str


class TurnRequest(BaseModel):
    text: str


class ChapterRequest(BaseModel):
    choice: str  # "end" | "continue"


@router.post("")
async def create_game(req: NewGame):
    try:
        run = load_run(req.run_id)
    except FileNotFoundError:
        raise HTTPException(404, "unknown run")
    base = next((s for s in run["states"] if s.card_id == req.card_id), None)
    if base is None:
        raise HTTPException(404, "card not in run")
    if base.error or not base.arc or not base.characters:
        raise HTTPException(400, "this card's ingestion is incomplete")
    cards, _ = load_cards(DATA_DIR)
    first_mes = next((c.first_mes for c in cards if c.card_id == req.card_id), "")
    llm = _client()
    game = engine.new_game(base, first_mes)
    _games[game.game_id] = game
    store.save(game)
    _spawn(game, engine.start_game(game, llm))
    return {"game_id": game.game_id}


@router.get("")
async def list_games():
    return store.list_games()


@router.get("/{game_id}")
async def get_game(game_id: str, since: int = 0, epoch: int = -1):
    game = _get(game_id)
    full = since == 0 or epoch != game.epoch
    entries = game.transcript if full else [e for e in game.transcript if e.seq > since]
    response = {
        "game_id": game.game_id, "epoch": game.epoch, "seq": game.seq, "busy": game.busy,
        "current_step": game.current_step, "full": full, "entries": entries, "models": _client().describe(),
        "world": game.model_dump(exclude={"transcript", "base"}),
    }
    if full:
        response["base"] = game.base.model_dump(include={"card_id", "card_name", "characters", "threads", "analysis", "player_integration"})
    return response


@router.post("/{game_id}/turn", status_code=202)
async def take_turn(game_id: str, req: TurnRequest):
    game = _get(game_id)
    if game.busy:
        raise HTTPException(409, "a turn is already running")
    if game.arc_state in ("awaiting_choice", "ended"):
        raise HTTPException(409, "the chapter has ended — choose how to continue" if game.arc_state == "awaiting_choice" else "the story has ended")
    text = req.text.strip()
    if not text:
        raise HTTPException(400, "empty input")
    store.snapshot(game)
    _spawn(game, engine.run_turn(game, text, _client()))
    return {"accepted": True, "turn": game.turn + 1}


@router.post("/{game_id}/chapter", status_code=202)
async def chapter_choice(game_id: str, req: ChapterRequest):
    game = _get(game_id)
    if game.busy:
        raise HTTPException(409, "a turn is already running")
    if game.arc_state != "awaiting_choice":
        raise HTTPException(409, "the chapter has not ended")
    if req.choice not in ("end", "continue"):
        raise HTTPException(400, "choice must be 'end' or 'continue'")
    store.snapshot(game)
    action = engine.end_story if req.choice == "end" else engine.continue_story
    _spawn(game, action(game, _client()))
    return {"accepted": True}


@router.post("/{game_id}/undo")
async def undo(game_id: str):
    game = _get(game_id)
    if game.busy:
        raise HTTPException(409, "a turn is running")
    previous = store.pop_snapshot(game)
    if previous is None:
        raise HTTPException(400, "nothing to undo")
    previous.epoch = game.epoch + 1
    previous.seq = game.seq + 1
    previous.busy = False
    _games[game_id] = previous
    store.save(previous)
    return {"turn": previous.turn}
