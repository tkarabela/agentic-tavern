"""Game API. Handlers are ``async`` so they run on the event loop and never see a half-mutated state."""

import asyncio
from typing import TYPE_CHECKING

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from agentic_tavern.cards import NormalizedCard, load_cards
from agentic_tavern.config import DATA_DIR, load_models, models_fingerprint
from agentic_tavern.ingest import load_opening, load_run, run_dir_of
from agentic_tavern.llm import Models

from . import engine, store
from .models import GameState, LastAction

if TYPE_CHECKING:
    from collections.abc import Coroutine

router = APIRouter(prefix="/api/games")

_games: dict[str, GameState] = {}
_tasks: set[asyncio.Task] = set()
_models: Models | None = None
_models_source: tuple | None = None  # models_fingerprint() of the config _models was built from


def models_client() -> Models:
    """The process-wide model clients, rebuilt whenever models.toml, llm-access*.txt or the env vars change (so
    fixed credentials apply without a restart)."""
    global _models, _models_source  # noqa: PLW0603 - lazily built process-wide client
    source = models_fingerprint()
    if _models is None or (_models_source is not None and source != _models_source):
        try:
            _models = Models.from_configs(load_models())
        except RuntimeError as exc:
            raise HTTPException(500, str(exc)) from exc
        _models_source = source
    return _models


def _card(card_id: str) -> NormalizedCard | None:
    cards, _ = load_cards(DATA_DIR)
    return next((c for c in cards if c.card_id == card_id), None)


def _get(game_id: str) -> GameState:
    if game_id in _games:
        return _games[game_id]
    try:
        game = store.load(game_id)
    except FileNotFoundError as exc:
        raise HTTPException(404, "unknown game") from exc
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


def _spawn(
    game: GameState, coro: Coroutine[object, object, None], *, variant: bool = False
) -> None:
    async def run() -> None:
        try:
            await coro
        except Exception as exc:  # noqa: BLE001 - background task: report any failure in the transcript
            engine.add_system(game, f"Turn failed: {type(exc).__name__}: {exc}"[:1000])
        finally:
            game.busy = False
            game.current_step = ""
            game.seq += 1
            store.save(game)
            if variant:
                store.save_variant(game)

    game.busy = True
    task = asyncio.create_task(run())
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


class NewGame(BaseModel):
    run_id: str
    card_id: str
    greeting: int = 0  # the card's opening: 0 = first message, n = alternate greeting n


class TurnRequest(BaseModel):
    text: str


class ChapterRequest(BaseModel):
    choice: str  # "end" | "continue"


class SwipeRequest(BaseModel):
    index: int


class ForkRequest(BaseModel):
    turn: int | None = None  # fork the state right after this turn (default: now)


def _replay(game: GameState, models: Models) -> Coroutine[object, object, None]:
    """The coroutine that redoes ``game.last_action`` (a swipe re-runs it from the pre-turn snapshot)."""
    a = game.last_action
    if a is None:
        raise HTTPException(409, "nothing to redo")
    if a.kind == "chapter":
        return (engine.end_story if a.choice == "end" else engine.continue_story)(game, models)
    return engine.run_turn(game, a.text, models)


def _begin(game: GameState, action: LastAction) -> None:
    """A new turn or chapter choice: the previous turn's swipe variants are moot; snapshot for undo."""
    store.clear_swipes(game)
    store.snapshot(
        game
    )  # before last_action changes: the snapshot keeps the previous turn's action for its swipes
    game.last_action, game.swipe_index, game.swipe_count = action, 0, 1


def _replace(game_id: str, old: GameState, new: GameState) -> GameState:
    """Make ``new`` the live state; the epoch bump makes clients reload everything."""
    # seq: past both histories, so entries added from now on never reuse a number either state already handed out
    new.game_id, new.epoch, new.seq, new.busy = (
        game_id,
        old.epoch + 1,
        max(old.seq, new.seq) + 1,
        False,
    )
    _games[game_id] = new
    return new


@router.post("", response_model=None)
async def create_game(req: NewGame) -> dict[str, object]:
    try:
        run = load_run(req.run_id)
    except FileNotFoundError as exc:
        raise HTTPException(404, "unknown run") from exc
    base = next((s for s in run["states"] if s.card_id == req.card_id), None)
    if base is None:
        raise HTTPException(404, "card not in run")
    if base.error or not base.arc or not base.characters:
        raise HTTPException(400, "this card's ingestion is incomplete")
    card = _card(req.card_id)
    if req.greeting and card is None:
        raise HTTPException(404, "the card file is gone; only its first opening can be played")
    try:
        opening = card.greeting(req.greeting) if card else ""
    except IndexError as exc:
        raise HTTPException(400, f"the card has no opening {req.greeting}") from exc
    llm = models_client()
    if req.greeting:  # prepared by an earlier game? otherwise start_game prepares it
        base = load_opening(run_dir_of(req.run_id), req.card_id, req.greeting) or base
    game = engine.new_game(base, opening, req.greeting)
    _games[game.game_id] = game
    store.save(game)
    _spawn(game, engine.start_game(game, llm, card))
    return {"game_id": game.game_id}


@router.post("/{game_id}/retry-start", status_code=202, response_model=None)
async def retry_start(game_id: str) -> dict[str, object]:
    """Write the opening again after it failed (e.g. bad credentials, since fixed): the game starts over cleanly."""
    game = _get(game_id)
    if game.busy:
        raise HTTPException(409, "a turn is running")
    if not engine.opening_missing(game):
        raise HTTPException(409, "the opening has already been written")
    models = models_client()
    base = game.base
    if base.greeting != game.greeting:
        base = load_opening(run_dir_of(game.run_id), game.card_id, game.greeting) or base
    fresh = engine.new_game(base, game.card_first_mes, game.greeting)
    fresh.created_at, fresh.title = game.created_at, game.title
    fresh = _replace(game_id, game, fresh)
    store.save(fresh)
    _spawn(fresh, engine.start_game(fresh, models, _card(game.card_id)))
    return {"accepted": True}


@router.get("", response_model=None)
async def list_games() -> list[dict[str, object]]:
    return store.list_games()


@router.get("/{game_id}", response_model=None)
async def get_game(game_id: str, since: int = 0, epoch: int = -1) -> dict[str, object]:
    game = _get(game_id)
    models = models_client()
    await models.detect_context()  # asks the servers once per process, then cached
    full = since == 0 or epoch != game.epoch
    entries = game.transcript if full else [e for e in game.transcript if e.seq > since]
    response: dict[str, object] = {
        "game_id": game.game_id,
        "epoch": game.epoch,
        "seq": game.seq,
        "busy": game.busy,
        "current_step": game.current_step,
        "full": full,
        "entries": entries,
        "models": models.describe(),
        "world": game.model_dump(exclude={"transcript", "base"}),
    }
    if full:
        response["base"] = game.base.model_dump(
            include={
                "card_id",
                "card_name",
                "characters",
                "threads",
                "analysis",
                "player_integration",
            }
        )
    return response


@router.post("/{game_id}/turn", status_code=202, response_model=None)
async def take_turn(game_id: str, req: TurnRequest) -> dict[str, object]:
    game = _get(game_id)
    if game.busy:
        raise HTTPException(409, "a turn is already running")
    if game.arc_state in ("awaiting_choice", "ended"):
        raise HTTPException(
            409,
            "the chapter has ended — choose how to continue"
            if game.arc_state == "awaiting_choice"
            else "the story has ended",
        )
    if engine.opening_missing(game):
        raise HTTPException(409, "the opening has not been written yet — retry it first")
    text = req.text.strip()
    if not text:
        raise HTTPException(400, "empty input")
    models = models_client()
    _begin(game, LastAction(kind="turn", text=text))
    _spawn(game, engine.run_turn(game, text, models))
    return {"accepted": True, "turn": game.turn + 1}


@router.post("/{game_id}/chapter", status_code=202, response_model=None)
async def chapter_choice(game_id: str, req: ChapterRequest) -> dict[str, object]:
    game = _get(game_id)
    if game.busy:
        raise HTTPException(409, "a turn is already running")
    if game.arc_state != "awaiting_choice":
        raise HTTPException(409, "the chapter has not ended")
    if req.choice not in ("end", "continue"):
        raise HTTPException(400, "choice must be 'end' or 'continue'")
    models = models_client()
    _begin(game, LastAction(kind="chapter", choice=req.choice))
    _spawn(game, _replay(game, models))
    return {"accepted": True}


@router.post("/{game_id}/undo", response_model=None)
async def undo(game_id: str) -> dict[str, object]:
    game = _get(game_id)
    if game.busy:
        raise HTTPException(409, "a turn is running")
    store.clear_swipes(game)
    previous = store.pop_snapshot(game)
    if previous is None:
        raise HTTPException(400, "nothing to undo")
    previous = _replace(game_id, game, previous)
    previous.swipe_index, previous.swipe_count = (
        0,
        1,
    )  # that turn's variants were dropped when it was played on
    store.save(previous)
    return {"turn": previous.turn}


@router.post("/{game_id}/reroll", status_code=202, response_model=None)
async def reroll(game_id: str) -> dict[str, object]:
    """Swipe: run the latest turn again from its pre-turn snapshot, keeping the current outcome as a variant."""
    game = _get(game_id)
    if game.busy:
        raise HTTPException(409, "a turn is running")
    if (
        game.last_action is None
    ):  # saves from before 0.3.0: the latest player turn is in the transcript
        typed = next(
            (
                e.text
                for e in reversed(game.transcript)
                if e.kind == "player" and e.turn == game.turn
            ),
            "",
        )
        game.last_action = LastAction(kind="turn", text=typed) if typed else None
    previous = store.load_snapshot(game) if game.last_action and game.turn >= 1 else None
    if previous is None:
        raise HTTPException(400, "nothing to reroll")
    models = models_client()
    count = store.variant_count(game)
    if count == 0:
        game.swipe_index = 0
    store.save_variant(
        game
    )  # the outcome we are leaving (kept in sync: it may have been played on since)
    count = max(count, game.swipe_index + 1)
    fresh = _replace(game_id, game, previous)
    fresh.last_action, fresh.swipe_index, fresh.swipe_count = game.last_action, count, count + 1
    _spawn(fresh, _replay(fresh, models), variant=True)
    return {"accepted": True, "variant": count}


@router.post("/{game_id}/swipe", response_model=None)
async def swipe(game_id: str, req: SwipeRequest) -> dict[str, object]:
    """Switch the latest turn to another of its variants; the chosen one becomes the canonical state."""
    game = _get(game_id)
    if game.busy:
        raise HTTPException(409, "a turn is running")
    count = store.variant_count(game)
    if not 0 <= req.index < count:
        raise HTTPException(400, f"no variant {req.index}")
    store.save_variant(game)
    variant = store.load_variant(game, req.index)
    if variant is None:
        raise HTTPException(404, f"variant {req.index} is missing")
    chosen = _replace(game_id, game, variant)
    chosen.swipe_index, chosen.swipe_count = req.index, count
    store.save(chosen)
    return {"index": req.index, "count": count}


@router.post("/{game_id}/fork", response_model=None)
async def fork_game(game_id: str, req: ForkRequest) -> dict[str, object]:
    game = _get(game_id)
    if game.busy:
        raise HTTPException(409, "a turn is running")
    turn = game.turn if req.turn is None else req.turn
    if not 0 <= turn <= game.turn:
        raise HTTPException(400, f"turn must be between 0 and {game.turn}")
    try:
        forked = store.fork(game, turn)
    except FileNotFoundError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"game_id": forked.game_id, "turn": turn}
