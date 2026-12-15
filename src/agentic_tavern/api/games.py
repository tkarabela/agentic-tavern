"""Game API: thin HTTP wrappers around ``GameSessions``.

Handlers are ``async`` so they run on the event loop and never see a half-mutated state. Long work (turns,
openings, chapters) runs in the background; clients follow it on ``GET /api/games/{game_id}/events``, a stream
of the game's changes (or by polling ``GET /api/games/{game_id}``).
"""

import asyncio
from collections.abc import AsyncGenerator  # FastAPI reads the stream's item type from it
from contextlib import suppress
from typing import TYPE_CHECKING, Annotated, Literal

from fastapi import APIRouter, Depends
from fastapi.responses import FileResponse, Response
from fastapi.sse import EventSourceResponse
from pydantic import TypeAdapter

from agentic_tavern.chat.book import Book, BookEntry
from agentic_tavern.errors import NotFoundError
from agentic_tavern.game import commands, export, facts, readout
from agentic_tavern.game.state import GameState, GameWorld
from agentic_tavern.game.steps import step_data
from agentic_tavern.game.story import opening_missing
from agentic_tavern.llm.trace import LLMCall
from agentic_tavern.llm.usage import GameUsage, tally
from agentic_tavern.settings import SettingsError
from agentic_tavern.storage.portraits import MEDIA_TYPES, media_type

from .cards import attachment
from .deps import GamesDep, GameStoreDep, ModelsDep, ServicesDep
from .schemas import (
    Accepted,
    BaseView,
    BookEdit,
    ChapterRequest,
    CommandAccepted,
    CommandInfo,
    CommandRequest,
    EditRequest,
    EditResult,
    EntryView,
    ErrorDetail,
    ForkRequest,
    ForkResult,
    GameCreated,
    GameSummary,
    GameView,
    GaugeEdit,
    GaugeEdited,
    MakeActorRequest,
    NewGame,
    RerollAccepted,
    StepRecord,
    SwipeRequest,
    SwipeResult,
    TurnAccepted,
    TurnRequest,
    UndoResult,
)

if TYPE_CHECKING:
    from agentic_tavern.llm.models import Models
    from agentic_tavern.storage import GameStore

# an idle event stream wakes this often to pick up a changed model config (tavern.toml)
IDLE_REFRESH_S = 15.0
_WORLD = TypeAdapter(GameWorld)
# world fields every event carries on its own: a change to them alone does not resend the world
_EVENT_FIELDS = {"epoch", "seq", "busy", "current_step"}

router = APIRouter(
    prefix="/api/games",
    responses={
        400: {"model": ErrorDetail},
        404: {"model": ErrorDetail},
        409: {
            "model": ErrorDetail,
            "description": "A turn is running, or the game is in the wrong state",
        },
        500: {"model": ErrorDetail, "description": "No usable model config"},
    },
)


@router.post("")
async def create_game(req: NewGame, games: GamesDep) -> GameCreated:
    game = games.create(req.run_id, req.card_id, req.greeting, req.mode, req.player)
    return GameCreated(game_id=game.game_id)


@router.get("")
async def list_games(store: GameStoreDep) -> list[GameSummary]:
    return [GameSummary.model_validate(g) for g in store.list()]


def _view(
    game: GameState, models: Models, store: GameStore, since: int, epoch: int, *, world: bool
) -> GameView:
    full = since == 0 or epoch != game.epoch
    world = world or full
    return GameView(
        game_id=game.game_id,
        epoch=game.epoch,
        seq=game.seq,
        busy=game.busy,
        current_step=game.current_step,
        full=full,
        opening_missing=opening_missing(game),
        entries=[EntryView.of(e) for e in game.transcript if full or e.seq > since],
        models=models.describe(),
        world=game if world else None,  # serialized as GameWorld: no transcript, no base
        readout=readout.of(game) if world else None,
        base=BaseView.model_validate(game.base, from_attributes=True) if full else None,
        player_portrait=store.portrait(game.game_id) is not None if full else None,
        fork_turns=store.fork_turns(game) if world else None,
    )


@router.get("/commands")
async def list_commands() -> list[CommandInfo]:
    """TASK-116.1: the slash commands a staged game takes."""
    return [CommandInfo(name=c.name, arg=c.arg, help=c.help) for c in commands.COMMANDS]


@router.get("/{game_id}")
async def get_game(
    game_id: str, games: GamesDep, models: ModelsDep, since: int = 0, epoch: int = -1
) -> GameView:
    """The game's state, with the transcript entries changed since ``since`` (everything after an epoch change)."""
    game = games.get(game_id)
    await models.detect_context()  # asks the servers once per process, then cached
    return _view(game, models, games.store, since, epoch, world=True)


async def _known_game(game_id: str, games: GamesDep) -> str:
    games.get(game_id)  # an unknown game is a 404, before the stream starts
    return game_id


# errors come before the stream starts, as JSON (the router's ``responses`` would document them as events)
_JSON_ERROR = {
    "content": {"application/json": {"schema": {"$ref": "#/components/schemas/ErrorDetail"}}}
}


@router.get(
    "/{game_id}/events",
    response_class=EventSourceResponse,
    responses=dict.fromkeys((400, 404, 409, 500), _JSON_ERROR),
)
async def game_events(
    game_id: Annotated[str, Depends(_known_game)],
    services: ServicesDep,
    models: ModelsDep,
    since: int = 0,
    epoch: int = -1,
) -> AsyncGenerator[GameView]:
    """The game as it changes: an event per change, each a ``GameView`` of what changed since the previous one.

    The first event answers ``since`` and ``epoch`` as ``GET /api/games/{game_id}`` would; a client that
    reconnects passes the last event's ``seq`` and ``epoch``. ``world`` is left out while it has not changed.
    The stream ends when the server stops.
    """
    games = services.games
    sent: tuple[object, ...] | None = None
    world = b""
    while not games.closing:
        # a broken config: keep describing the models from the last good one
        with suppress(SettingsError):
            models = services.models.get()
        await models.detect_context()
        # taken before reading the state, so no change slips in between
        changed = games.changes(game_id)
        game = games.get(game_id)
        mark = (game.epoch, game.seq, game.busy, game.current_step, models)
        if mark != sent:
            current = _WORLD.dump_json(game, exclude=_EVENT_FIELDS)
            view = _view(game, models, games.store, since, epoch, world=current != world)
            # before the yield: the game may change again before the generator resumes
            since, epoch, sent, world = game.seq, game.epoch, mark, current
            yield view
        with suppress(TimeoutError):
            await asyncio.wait_for(changed.wait(), IDLE_REFRESH_S)


@router.get(
    "/{game_id}/portrait",
    response_class=FileResponse,
    responses={200: {"content": {t: {} for t in MEDIA_TYPES.values()}, "description": "The image"}},
)
async def get_game_portrait(game_id: str, games: GamesDep) -> FileResponse:
    """The player's portrait as it was when the game started."""
    games.get(game_id)  # an unknown game is a 404
    path = games.store.portrait(game_id)
    if path is None:
        raise NotFoundError("the game has no player portrait")
    return FileResponse(path, media_type=media_type(path))


@router.get("/{game_id}/entries/{entry_id}/calls")
async def step_calls(game_id: str, entry_id: int, games: GamesDep) -> list[LLMCall]:
    """The LLM calls of a step entry, prompts and responses included (its ``StepView`` only counts them)."""
    entry = next((e for e in games.get(game_id).transcript if e.id == entry_id), None)
    if entry is None or entry.step is None:
        raise NotFoundError("no such step")
    return games.store.calls(game_id, entry)


@router.get("/{game_id}/entries/{entry_id}/data")
async def step_record(game_id: str, entry_id: int, games: GamesDep) -> StepRecord:
    """TASK-066: a step entry's whole record (its ``StepView`` leaves it out once the step is read from a save)."""
    entry = next((e for e in games.get(game_id).transcript if e.id == entry_id), None)
    if entry is None or entry.step is None:
        raise NotFoundError("no such step")
    return StepRecord(data=step_data(entry.step.name, games.store.step_data(game_id, entry)))


@router.get("/{game_id}/facts")
async def game_facts(game_id: str, games: GamesDep) -> facts.GameFacts:
    """TASK-056: the fact store's views: what holds now, what each character holds (stale versions included), who
    holds an old version, and what the checks refused."""
    return facts.views(games.get(game_id))


@router.get("/{game_id}/usage")
async def game_usage(game_id: str, games: GamesDep) -> GameUsage:
    """TASK-050: the game's token usage, every attempt of its steps as it stands, totalled per stage and per model."""
    game = games.get(game_id)
    return tally(games.store.game_calls(game))


@router.post("/{game_id}/retry-start", status_code=202)
async def retry_start(game_id: str, games: GamesDep) -> Accepted:
    """Write the opening again after it failed (e.g. bad credentials, since fixed): the game starts over cleanly."""
    games.retry_start(game_id)
    return Accepted()


@router.post("/{game_id}/cancel", status_code=202)
async def cancel_action(game_id: str, games: GamesDep) -> Accepted:
    """TASK-104.2: stop the action running on the game (a turn, a chapter choice, a reroll, the opening, Make actor).
    Its model call in flight is closed and the game goes back to where it was before it; a cancelled opening can be
    retried. The event stream shows it done."""
    games.cancel(game_id)
    return Accepted()


@router.get(
    "/{game_id}/download",
    response_class=Response,
    responses={
        200: {
            "content": {"text/markdown": {}, "application/jsonl": {}},
            "description": "The story as a file",
        }
    },
)
async def download_game(
    game_id: str,
    games: GamesDep,
    format: Literal["md", "jsonl"] = "md",  # noqa: A002 - the query parameter's name
) -> Response:
    """TASK-104.4: the story as a file to save: Markdown (``md``) or a SillyTavern chat (``jsonl``)."""
    game = games.get(game_id)
    text = export.markdown(game) if format == "md" else export.sillytavern(game)
    stem = (game.title or game.base.card_name or game_id).replace("/", "-").replace("\\", "-")
    return Response(
        text.encode("utf-8"),
        media_type="text/markdown; charset=utf-8" if format == "md" else "application/jsonl",
        headers={"Content-Disposition": attachment(f"{stem}.{format}")},
    )


@router.post("/{game_id}/turn", status_code=202)
async def take_turn(game_id: str, req: TurnRequest, games: GamesDep) -> TurnAccepted:
    return TurnAccepted(turn=games.take_turn(game_id, req.text))


@router.post("/{game_id}/command", status_code=202)
async def run_command(game_id: str, req: CommandRequest, games: GamesDep) -> CommandAccepted:
    """TASK-116.1: a slash command in a staged game (``GET /api/games/commands`` lists them), carried out as named,
    never played as a turn: 400 for an unknown one or one used wrongly, 409 for a chat game or the wrong moment."""
    return CommandAccepted(name=games.command(game_id, req.text).name)


@router.post("/{game_id}/chapter", status_code=202)
async def chapter_choice(game_id: str, req: ChapterRequest, games: GamesDep) -> Accepted:
    games.choose_chapter(game_id, req.choice)
    return Accepted()


@router.post("/{game_id}/characters/{character_id}/make-actor", status_code=202)
async def make_actor(
    game_id: str, character_id: str, req: MakeActorRequest, games: GamesDep
) -> Accepted:
    """Give a person introduced in play an actor of their own, built like a card character's (record, view of the
    player, backstory events); the brief is canon. Runs in the background, recorded as a step."""
    games.make_actor(game_id, character_id, req.brief)
    return Accepted()


@router.post("/{game_id}/gauges/{gauge_id}")
async def edit_gauge(game_id: str, gauge_id: str, req: GaugeEdit, games: GamesDep) -> GaugeEdited:
    """Set one of the card's gauges (the status line's numbers) to a value, or remove it (no value). It goes through
    the gauges' one write path, clamped to the range and logged; the next reply's status line shows it."""
    return GaugeEdited(change=games.edit_gauge(game_id, gauge_id, req.value, req.note))


@router.get("/{game_id}/book")
async def get_book(game_id: str, games: GamesDep) -> Book:
    """TASK-048.7: a chat game's book: its entries (deleted ones too, flagged), who the keeper last saw in the
    scene, and the core block of the last request."""
    return games.book(game_id)


@router.patch("/{game_id}/book/{entry_id}")
async def edit_book_entry(game_id: str, entry_id: int, req: BookEdit, games: GamesDep) -> BookEntry:
    """TASK-048.7: change an entry of the book: its text (which locks it against the keeper), or a flag."""
    return games.edit_book(game_id, entry_id, req.model_dump(exclude_none=True))


@router.post("/{game_id}/entries/{entry_id}/edit")
async def edit_entry(game_id: str, entry_id: int, req: EditRequest, games: GamesDep) -> EditResult:
    """Rewrite a message of a chat game, the player's or the writer's: later turns are built on the new text."""
    return EditResult(entry_id=games.edit(game_id, entry_id, req.text))


@router.post("/{game_id}/undo")
async def undo(game_id: str, games: GamesDep) -> UndoResult:
    return UndoResult(turn=games.undo(game_id))


@router.post("/{game_id}/reroll", status_code=202)
async def reroll(game_id: str, games: GamesDep) -> RerollAccepted:
    """Swipe: run the latest turn again from its pre-turn snapshot, keeping the current outcome as a variant."""
    return RerollAccepted(variant=games.reroll(game_id))


@router.post("/{game_id}/swipe")
async def swipe(game_id: str, req: SwipeRequest, games: GamesDep) -> SwipeResult:
    """Switch the latest turn to another of its variants; the chosen one becomes the canonical state."""
    return SwipeResult(index=req.index, count=games.swipe(game_id, req.index))


@router.post("/{game_id}/fork")
async def fork_game(game_id: str, req: ForkRequest, games: GamesDep) -> ForkResult:
    forked, turn = games.fork(game_id, req.turn)
    return ForkResult(game_id=forked.game_id, turn=turn)
