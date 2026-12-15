"""Live games: the loaded games, their background turns, and the game actions behind the API.

Every method runs on the event loop (the API handlers are ``async``), so none of them ever sees a half-mutated
state. Failures are raised as ``errors.TavernError`` subclasses, which the API turns into HTTP responses.
Clients follow a game's changes through ``changes`` (the engine reports them via ``GameState.touch``).
"""

import asyncio
import logging
import time
from contextlib import suppress
from typing import TYPE_CHECKING

from agentic_tavern.errors import ConflictError, InvalidRequestError, NotFoundError
from agentic_tavern.llm.speculation import Speculation
from agentic_tavern.models import PlayerProfile, SessionState
from agentic_tavern.storage.prepared import player_key

from . import commands as C
from . import gauges as G
from . import record_lane as R
from .chat import edit_book, edit_message, editable, new_chat_game, run_chat_turn, start_chat
from .context import TurnContext
from .enums import ActionKind, ArcState, ChapterChoice, EntryKind, GameMode, StepStatus
from .ids import is_adhoc
from .stages.promote import add_character, promote_character
from .state import GameState, LastAction
from .story import (
    CLOSABLE,
    close_chapter,
    continue_story,
    end_story,
    new_game,
    opening_missing,
    start_game,
)
from .transcript import add_system
from .turn import run_turn, speculate
from .world import chapter_end_offered

if TYPE_CHECKING:
    from collections.abc import Callable, Coroutine, Mapping
    from pathlib import Path

    from agentic_tavern.cards import CardLibrary
    from agentic_tavern.chat.book import Book, BookEntry
    from agentic_tavern.llm.models import ModelsProvider
    from agentic_tavern.settings import SettingsSource
    from agentic_tavern.storage import Storage


MAX_BRIEF = 4000  # characters in a "Make actor" brief

log = logging.getLogger(__name__)


class GameSessions:
    def __init__(
        self,
        cards: CardLibrary,
        storage: Storage,
        settings: SettingsSource,
        models: ModelsProvider,
    ) -> None:
        self.cards = cards
        self.storage = storage
        self.store = storage.games
        self.settings = settings
        self.models = models
        self._games: dict[str, GameState] = {}
        self._tasks: set[asyncio.Task] = set()
        self._lanes: dict[
            str, asyncio.Task
        ] = {}  # per game: its record lane, running after a turn (TASK-055)
        self._changes: dict[str, asyncio.Event] = {}  # per game: set at its next change
        # TASK-104.2: per game, the action running in the background, and whether the player cancelled it
        self._running: dict[str, asyncio.Task] = {}
        self._cancelled: set[str] = set()
        self.closing = False  # the server is stopping: followers should stop following

    # --- loading and background work ---------------------------------------------------------------------

    def get(self, game_id: str) -> GameState:
        """The live state of a game, loaded from disk on first use."""
        if game_id in self._games:
            return self._games[game_id]
        try:
            game = self.store.load(game_id)
        except FileNotFoundError as exc:
            raise NotFoundError("unknown game") from exc
        if game.busy:  # the server stopped mid-turn
            game.busy = False
            for e in game.transcript:
                e.streaming = False
                if e.step and e.step.status == StepStatus.RUNNING:
                    e.step.status = StepStatus.ERROR
                    e.step.summary = "interrupted (server restarted)"
            add_system(game, "The previous turn was interrupted. Use Undo to roll it back.")
        return self._keep(game)

    def changes(self, game_id: str) -> asyncio.Event:
        """An event set at the game's next change. Take it *before* reading the state, then wait on it."""
        return self._changes.setdefault(game_id, asyncio.Event())

    def close(self) -> None:
        """The server is stopping: wake every follower to see ``closing``."""
        self.closing = True
        for event in self._changes.values():
            event.set()
        self._changes.clear()

    def _notify(self, game_id: str) -> None:
        event = self._changes.pop(game_id, None)
        if event is not None:
            event.set()

    def _keep(self, game: GameState) -> GameState:
        """Make ``game`` the live state of its id (a load, or a replacement); its followers hear of it."""
        game_id = game.game_id
        self._games[game_id] = game
        game.follow(lambda: self._notify(game_id))
        self._notify(game_id)
        return game

    def _context(self, game: GameState) -> TurnContext:
        """The models and settings for work on ``game`` (``settings.SettingsError`` if they are unusable)."""
        run_id = game.run_id

        def keep_opening(state: SessionState) -> None:
            with suppress(FileNotFoundError):  # the run is gone: only this game keeps the opening
                self.storage.runs.get(run_id).save_opening(state)

        return TurnContext(self.models.get(), self.settings.get(), keep_opening)

    def _idle(self, game_id: str, busy: str = "a turn is running") -> GameState:
        game = self.get(game_id)
        if game.busy:
            raise ConflictError(busy)
        return game

    def _spawn(
        self,
        game: GameState,
        coro: Coroutine[object, object, None],
        *,
        variant: bool = False,
        begin: Callable[[], None] | None = None,
        ahead: Callable[[GameState], Coroutine[object, object, None]] | None = None,
        restore: Callable[[GameState, bool], GameState | None] | None = None,
    ) -> None:
        """Run ``coro`` in the background, the game busy meanwhile. First the record lane's work is settled (TASK-055):
        the lane still running after the last turn is waited for, and a queue left without one (a fork, a server
        restart) is run; then ``begin`` (a new turn's snapshot for undo, which must hold what the lane wrote). After
        it, the lane starts on what ``coro`` queued.

        TASK-084: ``ahead`` (a new turn's first stages, ``turn.speculate``) runs on a copy of the game while the lane
        is waited for, its calls made ahead; ``coro`` takes their answers where its requests are the same
        (``llm.speculation``). Only while a lane runs and ``[game] calls_ahead`` is on.

        TASK-104.2: the player may cancel it (``cancel``). ``restore`` is then given the game left and whether
        ``begin`` ran, and returns the state the game goes back to (None: the game stays as it is)."""
        lane = self._lanes.get(game.game_id)
        spec = self._ahead(game, lane, ahead)
        begun = False

        async def run() -> None:
            nonlocal begun
            cancelled = False
            try:
                await self._settle(game, lane)
                if begin is not None:
                    begin()
                    begun = True
                if spec is None:
                    await coro
                else:
                    spec.close()
                    with spec.serving():
                        await coro
                    log.info(
                        "%s: %d of %d call(s) made ahead taken (%s; not taken: %s)",
                        game.game_id,
                        spec.taken,
                        spec.sent,
                        ", ".join(spec.stages_taken) or "none",
                        ", ".join(spec.left()) or "none",
                    )
            except asyncio.CancelledError:
                if game.game_id not in self._cancelled:
                    raise  # the server is stopping: the game is marked interrupted at its next load
                cancelled = True
                task = asyncio.current_task()
                if task is not None:
                    task.uncancel()
            except Exception as exc:  # noqa: BLE001 - background task: report any failure in the transcript
                add_system(game, f"Turn failed: {type(exc).__name__}: {exc}"[:1000])
            finally:
                if spec is not None:
                    spec.close()
                    spec.discard()
                if self._running.get(game.game_id) is asyncio.current_task():
                    del self._running[game.game_id]
                self._cancelled.discard(game.game_id)
                game.busy = False
                game.current_step = ""
                if cancelled:
                    self._after_cancel(game, restore(game, begun) if restore else None)
                else:
                    game.touch()
                    self.store.save(game)
                    if variant:
                        self.store.save_variant(game)
                    self._start_lane(game)

        game.busy = True
        self._notify(game.game_id)
        task = asyncio.create_task(run())

        def unstarted(t: asyncio.Task) -> None:
            """Cancelled before its first step (``run`` never ran): the action never started."""
            if t.cancelled():
                coro.close()
                self._running.pop(game.game_id, None)
                self._cancelled.discard(game.game_id)
                game.busy = False
                game.touch()

        task.add_done_callback(unstarted)
        self._running[game.game_id] = task
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    def _after_cancel(self, game: GameState, restored: GameState | None) -> None:
        """TASK-104.2: the cancelled action's game made whole: ``restored`` (the state before it) becomes the live
        state, or else ``game`` stays, its steps still running marked as cancelled."""
        if restored is not None and restored is not game:
            game = self._replace(game.game_id, game, restored)
        for e in game.transcript:
            if e.streaming:
                e.streaming = False
            if e.step is not None and e.step.status == StepStatus.RUNNING:
                e.step.status = StepStatus.ERROR
                e.step.summary = "cancelled"
        add_system(game, "Cancelled.")
        self.store.save(game)
        log.info("%s: the action was cancelled", game.game_id)

    def cancel(self, game_id: str) -> None:
        """TASK-104.2: stop the action running on the game (a turn, a chapter choice, a reroll, the opening, Make
        actor). Its model call in flight is closed; the game goes back to where it was before the action."""
        game = self.get(game_id)
        task = self._running.get(game_id)
        if not game.busy or task is None or task.done():
            raise ConflictError("nothing is running")
        self._cancelled.add(game_id)
        task.cancel()

    def _back_to_snapshot(self, game: GameState, begun: bool, turn: int) -> GameState | None:  # noqa: FBT001 - as _spawn calls it
        """``restore`` for a turn or a chapter choice: the snapshot ``begin`` took before turn ``turn``, if it ran."""
        if not begun:
            return None
        previous = self.store.pop_snapshot(game, turn)
        if previous is not None:
            previous.swipe_index, previous.swipe_count = 0, 1  # begin dropped the variants
        return previous

    def _ahead(
        self,
        game: GameState,
        lane: asyncio.Task | None,
        ahead: Callable[[GameState], Coroutine[object, object, None]] | None,
    ) -> Speculation | None:
        """TASK-084: start ``ahead`` on a copy of ``game`` when the record lane is still running; its speculation."""
        if ahead is None or lane is None or lane.done() or not self.settings.get().game.calls_ahead:
            return None
        spec = Speculation(turn=game.turn + 1)
        copy = game.model_copy(deep=True)
        copy.follow(None)  # the copy is nobody's to follow, and is never saved

        async def go() -> None:
            with (
                spec.recording(),
                suppress(Exception),
            ):  # a failure ahead costs only the time it would have saved
                await ahead(copy)

        spec.task = task = asyncio.create_task(go())
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return spec

    async def _settle(self, game: GameState, lane: asyncio.Task | None) -> None:
        """Wait for ``lane``, then run whatever record work is still queued (``record_lane``; it never raises)."""
        started = time.perf_counter()
        if lane is not None and not lane.done():
            try:  # shielded: cancelling the action that waits (TASK-104.2) leaves the lane running
                await asyncio.shield(lane)
            except asyncio.CancelledError:
                task = asyncio.current_task()
                if task is not None and task.cancelling():
                    raise  # this action was cancelled, not the lane
            log.info(
                "%s: the next action waited %.1f s for the record lane",
                game.game_id,
                time.perf_counter() - started,
            )
        if R.pending(game):
            await R.run_pending(game, self._context(game))
            log.info(
                "%s: ran the queued record work first, %.1f s",
                game.game_id,
                time.perf_counter() - started,
            )

    def _start_lane(self, game: GameState) -> None:
        """Start the record lane on ``game``'s queue in the background, once its turn is over (TASK-055)."""
        game_id = game.game_id
        if not R.pending(game) or self._games.get(game_id) is not game or game_id in self._lanes:
            return
        try:
            ctx = self._context(game)
        except Exception:  # noqa: BLE001 - unusable settings: the queue waits for the next action, which reports them
            return

        async def lane() -> None:
            started = time.perf_counter()
            try:
                await R.run_pending(game, ctx)
            finally:
                log.info(
                    "%s: the record lane ran %.1f s after turn %d",
                    game_id,
                    time.perf_counter() - started,
                    game.turn,
                )
                if self._lanes.get(game_id) is task:
                    del self._lanes[game_id]
                if self._games.get(game_id) is game and not game.busy:
                    game.current_step = ""
                    game.touch()
                    self.store.save(game)

        task = asyncio.create_task(lane())
        self._lanes[game_id] = task
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    def _begin(self, game: GameState, ctx: TurnContext, action: LastAction) -> None:
        """A new turn or chapter choice: the previous turn's swipe variants are moot; snapshot for undo."""
        self.store.clear_swipes(game)
        # before last_action changes: the snapshot keeps the previous turn's action for its swipes
        self.store.snapshot(game, ctx.game.undo_turns)
        game.last_action, game.swipe_index, game.swipe_count = action, 0, 1

    def _replace(self, game_id: str, old: GameState, new: GameState) -> GameState:
        """Make ``new`` the live state; the epoch bump makes clients reload everything. A record lane still running
        on ``old`` is cancelled: what it would write belongs to the state left (``new`` has its own queue)."""
        if (lane := self._lanes.pop(game_id, None)) is not None:
            lane.cancel()
        # seq: past both histories, so entries added from now on never reuse a number either state handed out
        new.game_id, new.epoch, new.seq, new.busy = (
            game_id,
            old.epoch + 1,
            max(old.seq, new.seq) + 1,
            False,
        )
        return self._keep(new)

    @staticmethod
    def _replay(game: GameState, ctx: TurnContext) -> Coroutine[object, object, None]:
        """The coroutine that redoes ``game.last_action`` (a swipe re-runs it from the pre-turn snapshot)."""
        a = game.last_action
        if a is None:
            raise ConflictError("nothing to redo")
        if a.kind == ActionKind.CHAPTER:
            return (end_story if a.choice == ChapterChoice.END else continue_story)(game, ctx)
        if a.kind == ActionKind.CLOSE:  # TASK-116.2
            return close_chapter(game, ctx)
        if game.mode == GameMode.CHAT:
            return run_chat_turn(game, a.text, ctx)
        return run_turn(game, a.text, ctx)

    # --- actions -------------------------------------------------------------------------------------------

    def create(
        self,
        run_id: str,
        card_id: str,
        greeting: int,
        mode: GameMode | None = None,
        player: str = "",
    ) -> GameState:
        """Start a game: a staged one from an ingested card, its opening written in the background; or (TASK-047) a
        chat game from the card itself. ``mode``: default ``[game] mode``. A chat game's player is the saved player
        ``player`` (a slug), or else the run's. TASK-104.1: a staged game without ``run_id`` starts from the card as
        prepared for the saved player ``player`` and opening ``greeting`` (``POST /api/prepare``)."""
        mode = mode or GameMode(self.settings.get().game.mode)
        if mode == GameMode.CHAT:
            return self._create_chat(run_id, card_id, greeting, player)
        if not run_id:
            return self._create_prepared(card_id, greeting, player)
        try:
            run = self.storage.runs.get(run_id)
        except FileNotFoundError as exc:
            raise NotFoundError("unknown run") from exc
        base = next((s for s in run.states() if s.card_id == card_id), None)
        if base is None:
            raise NotFoundError("card not in run")
        if base.error or not base.arc or not base.characters:
            raise InvalidRequestError("this card's ingestion is incomplete")
        card = self.cards.get(card_id)
        if greeting and card is None:
            raise NotFoundError("the card file is gone; only its first opening can be played")
        try:
            opening = card.greeting(greeting) if card else ""
        except IndexError as exc:
            raise InvalidRequestError(f"the card has no opening {greeting}") from exc
        if greeting:  # prepared by an earlier game? otherwise start_game prepares it
            base = run.load_opening(card_id, greeting) or base
        game = new_game(base, opening, greeting, game_id=self.store.new_id())
        ctx = self._context(game)
        self._keep(game)
        self.store.save(game)
        self.store.set_portrait(game.game_id, run.portrait())
        self._spawn(game, start_game(game, ctx, card))
        return game

    def _saved_player(self, slug: str) -> tuple[PlayerProfile, Path | None]:
        """A saved player's profile and portrait (NotFoundError for an unknown one)."""
        found = next((p for p in self.storage.players.list() if p["slug"] == slug), None)
        if found is None:
            raise NotFoundError("unknown player")
        return found["profile"], self.storage.players.portrait(slug)

    def _create_prepared(self, card_id: str, greeting: int, player: str) -> GameState:
        """TASK-104.1: a staged game from the card as prepared for the saved player ``player`` and the opening."""
        if not player:
            raise InvalidRequestError("a game needs a player (or a run to take the player from)")
        profile, portrait = self._saved_player(player)
        base = self.storage.prepared.load(card_id, player_key(profile), greeting)
        if base is None:
            raise ConflictError(
                "the card is not prepared for this player and opening yet: prepare it first"
            )
        card = self.cards.get(card_id)
        game = new_game(
            base, card.greeting(greeting) if card else "", greeting, game_id=self.store.new_id()
        )
        ctx = self._context(game)
        self._keep(game)
        self.store.save(game)
        self.store.set_portrait(game.game_id, portrait)
        self._spawn(game, start_game(game, ctx, card))
        return game

    def _create_chat(self, run_id: str, card_id: str, greeting: int, player: str) -> GameState:
        """TASK-047.2: a chat game from the card's own text, with no ingestion call; the greeting is its first
        message."""
        card = self.cards.get(card_id)
        if card is None:
            raise NotFoundError("unknown card")
        try:
            card.greeting(greeting)
        except IndexError as exc:
            raise InvalidRequestError(f"the card has no opening {greeting}") from exc
        portrait = None
        if player:
            profile, portrait = self._saved_player(player)
        elif run_id:
            try:
                run = self.storage.runs.get(run_id)
            except FileNotFoundError as exc:
                raise NotFoundError("unknown run") from exc
            profile = next((s.player for s in run.states() if s.card_id == card_id), None)
            if profile is None:
                raise NotFoundError("card not in run")
            portrait = run.portrait()
        else:
            raise InvalidRequestError(
                "a chat game needs a player (or a run to take the player from)"
            )
        base = SessionState(
            card_id=card.card_id,
            card_name=card.name,
            source_file=card.source_file,
            run_id=run_id,
            player=profile,
            greeting=greeting,
        )
        game = new_chat_game(base, card, greeting, game_id=self.store.new_id())
        ctx = self._context(game)
        self._keep(game)
        self.store.save(game)
        self.store.set_portrait(game.game_id, portrait)
        self._spawn(game, start_chat(game, ctx))
        return game

    def edit(self, game_id: str, entry_id: int, text: str) -> int:
        """TASK-047.8: rewrite a message of a chat game, the player's or the writer's; later turns are built on the
        new text. Not a turn: undoing the turn the message is in, or an earlier one, undoes the edit too. Returns the
        entry's id."""
        game = self._idle(game_id)
        text = text.strip()
        if not text:
            raise InvalidRequestError("empty text")
        try:
            entry = editable(game, entry_id)
        except ValueError as exc:
            raise InvalidRequestError(str(exc)) from exc
        last_player = next(
            (e for e in reversed(game.transcript) if e.kind == EntryKind.PLAYER), None
        )
        if edit_message(game, entry_id, text):
            if (
                entry is last_player
                and game.last_action
                and game.last_action.kind == ActionKind.TURN
            ):
                game.last_action.text = text  # a reroll answers the message as it now reads
            elif entry.turn < game.turn:
                # the saved states that hold the message too: an undo, a reroll or a swipe keeps the edit
                self.store.rewrite(game, entry.turn, lambda s: edit_message(s, entry_id, text))
            self.store.save(game)
        return entry_id

    def book(self, game_id: str) -> Book:
        """TASK-048.7: a chat game's book (ConflictError for a staged game)."""
        game = self.get(game_id)
        if game.chat is None:
            raise ConflictError("a staged game has no book")
        return game.chat.book

    def edit_book(self, game_id: str, entry_id: int, changes: Mapping[str, object]) -> BookEntry:
        """TASK-048.7: the player changes an entry of the book (a text change locks it against the keeper). Not a
        turn: undoing the turn before it undoes it too, undoing a later turn keeps it."""
        game = self._idle(game_id)
        if game.chat is None:
            raise ConflictError("a staged game has no book")
        if game.chat.book.get(entry_id) is None:
            raise NotFoundError(f"no entry {entry_id} in the book")
        try:
            entry = edit_book(game, entry_id, changes)
        except ValueError as exc:
            raise InvalidRequestError(str(exc)) from exc
        self.store.save(game)
        return entry

    def retry_start(self, game_id: str) -> None:
        """Write the opening again after it failed (e.g. bad credentials, since fixed): the game starts over."""
        game = self._idle(game_id)
        if not opening_missing(game):
            raise ConflictError("the opening has already been written")
        ctx = self._context(game)
        base = game.base
        if base.greeting != game.greeting:
            base = self._opening(game) or base
        fresh = new_game(base, game.card_first_mes, game.greeting, game_id=game_id)
        fresh.created_at, fresh.title = game.created_at, game.title
        fresh = self._replace(game_id, game, fresh)
        self.store.save(fresh)
        self._spawn(fresh, start_game(fresh, ctx, self.cards.get(game.card_id)))

    def _opening(self, game: GameState) -> SessionState | None:
        """The game's alternate opening, if its run has it prepared."""
        try:
            run = self.storage.runs.get(game.run_id)
        except FileNotFoundError:
            return None
        return run.load_opening(game.card_id, game.greeting)

    def take_turn(self, game_id: str, text: str) -> int:
        """Run the player's turn in the background; returns its number."""
        game = self._idle(game_id, "a turn is already running")
        if game.arc_state in (ArcState.AWAITING_CHOICE, ArcState.ENDED):
            raise ConflictError(
                "the chapter has ended — choose how to continue"
                if game.arc_state == ArcState.AWAITING_CHOICE
                else "the story has ended"
            )
        if opening_missing(game):
            raise ConflictError("the opening has not been written yet — retry it first")
        if C.is_command(text):  # TASK-116.1: never played as a turn
            raise InvalidRequestError(
                "a slash command is not a turn: send it as a command (or start the line with // for a /)"
            )
        text = C.literal(text).strip()
        if not text:
            raise InvalidRequestError("empty input")
        ctx = self._context(game)
        play = run_chat_turn if game.mode == GameMode.CHAT else run_turn
        action = LastAction(kind=ActionKind.TURN, text=text)
        turn = game.turn + 1
        self._spawn(
            game,
            play(game, text, ctx),
            begin=lambda: self._begin(game, ctx, action),
            ahead=None if game.mode == GameMode.CHAT else lambda copy: speculate(copy, text, ctx),
            restore=lambda g, begun: self._back_to_snapshot(g, begun, turn),
        )
        return turn

    def choose_chapter(self, game_id: str, choice: ChapterChoice) -> None:
        """At the end of a chapter, or when its end is offered (the finale's climax is settled and the scene plays
        on): write the epilogue, or plan the next chapter."""
        game = self._idle(game_id, "a turn is already running")
        if game.mode == GameMode.CHAT:
            raise ConflictError("a chat game has no chapters")
        if game.arc_state != ArcState.AWAITING_CHOICE and not chapter_end_offered(game):
            raise ConflictError("the chapter has not ended")
        ctx = self._context(game)
        action = LastAction(kind=ActionKind.CHAPTER, choice=choice)

        async def work() -> None:  # the replay reads the action _begin sets, so it is made after it
            await self._replay(game, ctx)

        turn = game.turn + 1
        self._spawn(
            game,
            work(),
            begin=lambda: self._begin(game, ctx, action),
            restore=lambda g, begun: self._back_to_snapshot(g, begun, turn),
        )

    def command(self, game_id: str, text: str) -> C.Command:
        """TASK-116.1: carry out the player's slash command ``text`` (``commands``): in a staged game, as it is
        named. Returns the command."""
        game = self._idle(game_id, "a turn is already running")
        cmd = C.parse(text)
        if game.mode == GameMode.CHAT:
            raise ConflictError("slash commands are for staged games")
        if opening_missing(game):
            raise ConflictError("the opening has not been written yet — retry it first")
        if cmd.name == C.CLOSE_CHAPTER:
            self.close_chapter(game_id)
        else:
            self.add_character(game_id, cmd.arg)
        return cmd

    def close_chapter(self, game_id: str) -> None:
        """TASK-116.2: end the chapter now, offered or not (``story.close_chapter``); a turn of its own, undone as
        one."""
        game = self._idle(game_id, "a turn is already running")
        if game.mode == GameMode.CHAT:
            raise ConflictError("a chat game has no chapters")
        if game.arc_state not in CLOSABLE:
            raise ConflictError(
                "the chapter has already ended — choose how to continue"
                if game.arc_state == ArcState.AWAITING_CHOICE
                else "the story has ended"
            )
        ctx = self._context(game)
        action = LastAction(kind=ActionKind.CLOSE)
        turn = game.turn + 1
        self._spawn(
            game,
            close_chapter(game, ctx),
            begin=lambda: self._begin(game, ctx, action),
            restore=lambda g, begun: self._back_to_snapshot(g, begun, turn),
        )

    def add_character(self, game_id: str, description: str) -> None:
        """TASK-116.3: invent the person the player describes (canon), not yet in the story, with an actor of their
        own, in the background (``promote.add_character``). Not a turn, as Make actor is not: no snapshot, so
        undoing the latest turn also undoes this."""
        game = self._idle(game_id)
        if game.mode == GameMode.CHAT:
            raise ConflictError("a chat game has no actors")
        if game.arc_state == ArcState.ENDED:
            raise ConflictError("the story has ended")
        description = description.strip()
        if not description:
            raise InvalidRequestError("describe the person to add")
        if len(description) > MAX_BRIEF:
            raise InvalidRequestError(f"the description is longer than {MAX_BRIEF} characters")
        ctx = self._context(game)
        before = game.model_copy(deep=True)  # TASK-104.2: what a cancel goes back to
        before.follow(None)

        async def work() -> None:
            with suppress(Exception):  # the step shows the failure; nobody is added
                await add_character(game, ctx, description)

        self._spawn(game, work(), restore=lambda _g, _begun: before)

    def make_actor(self, game_id: str, character_id: str, brief: str = "") -> None:
        """Give a person introduced in play an actor of their own now, in the background; ``brief`` (the player's
        description of them) is canon. Not a turn: no snapshot, so undoing the latest turn also undoes this."""
        game = self._idle(game_id)
        c = next((x for x in game.extras if x.id == character_id), None)
        if c is None:
            raise NotFoundError("no such person introduced in play")
        if not is_adhoc(c):
            raise ConflictError(f"{c.name} is already an actor")
        if len(brief) > MAX_BRIEF:
            raise InvalidRequestError(f"the brief is longer than {MAX_BRIEF} characters")
        ctx = self._context(game)
        before = game.model_copy(deep=True)  # TASK-104.2: what a cancel goes back to
        before.follow(None)

        async def work() -> None:
            with suppress(
                Exception
            ):  # the step shows the failure; they stay voiced by the adjudicator
                await promote_character(game, ctx, character_id, brief, manual=True)

        self._spawn(game, work(), restore=lambda _g, _begun: before)

    def edit_gauge(self, game_id: str, gauge_id: str, value: int | None, note: str = "") -> str:
        """TASK-036: the player sets one of the card's gauges to ``value``, or (None) removes it, through the gauges'
        one write path; recorded in the transcript. Not a turn: no snapshot, so undoing the next turn keeps it.
        Returns what changed."""
        game = self._idle(game_id)
        if len(note) > MAX_BRIEF:
            raise InvalidRequestError(f"the note is longer than {MAX_BRIEF} characters")
        changed = G.edit(game, gauge_id, value, note.strip())
        if not changed:
            raise NotFoundError(f"this game keeps no gauge '{gauge_id}'")
        add_system(game, f"Gauge: {changed}" + (f" ({note.strip()})" if note.strip() else ""))
        self.store.save(game)
        return changed

    def undo(self, game_id: str) -> int:
        """Return to the state before the latest turn; returns the turn now current."""
        game = self._idle(game_id)
        self.store.clear_swipes(game)
        previous = self.store.pop_snapshot(game)
        if previous is None:
            raise InvalidRequestError(
                "nothing to undo"
                if game.turn < 1
                else "the state before this turn is no longer kept ([game] undo_turns)"
            )
        previous = self._replace(game_id, game, previous)
        previous.swipe_index, previous.swipe_count = 0, 1  # its variants went when it was played on
        self.store.save(previous)
        return previous.turn

    def reroll(self, game_id: str) -> int:
        """Swipe: run the latest turn again from its pre-turn snapshot, keeping the current outcome as a variant.

        Returns the index of the new variant.
        """
        game = self._idle(game_id)
        ctx = self._context(game)
        previous = self.store.load_snapshot(game) if game.last_action and game.turn >= 1 else None
        if previous is None:
            raise InvalidRequestError("nothing to reroll")
        count = self.store.variant_count(game)
        if count == 0:
            game.swipe_index = 0
        self.store.save_variant(
            game
        )  # the outcome we are leaving (kept in sync: it may have been played on)
        count = max(count, game.swipe_index + 1)
        left = game.swipe_index
        fresh = self._replace(game_id, game, previous)
        fresh.last_action, fresh.swipe_index, fresh.swipe_count = game.last_action, count, count + 1

        def back(g: GameState, _begun: bool) -> GameState | None:  # noqa: FBT001 - as _spawn calls it
            """TASK-104.2: a cancelled reroll goes back to the variant it left."""
            kept = self.store.load_variant(g, left)
            if kept is not None:
                kept.swipe_index, kept.swipe_count = left, count
            return kept

        self._spawn(fresh, self._replay(fresh, ctx), variant=True, restore=back)
        return count

    def swipe(self, game_id: str, index: int) -> int:
        """Switch the latest turn to another of its variants, which becomes the canonical state.

        Returns the number of variants.
        """
        game = self._idle(game_id)
        count = self.store.variant_count(game)
        if not 0 <= index < count:
            raise InvalidRequestError(f"no variant {index}")
        self.store.save_variant(game)
        variant = self.store.load_variant(game, index)
        if variant is None:
            raise NotFoundError(f"variant {index} is missing")
        chosen = self._replace(game_id, game, variant)
        chosen.swipe_index, chosen.swipe_count = index, count
        self.store.save(chosen)
        return count

    def fork(self, game_id: str, turn: int | None) -> tuple[GameState, int]:
        """Copy the game as it stood right after ``turn`` (default: now) into a new game."""
        game = self._idle(game_id)
        turn = game.turn if turn is None else turn
        if not 0 <= turn <= game.turn:
            raise InvalidRequestError(f"turn must be between 0 and {game.turn}")
        try:
            forked = self.store.fork(game, turn)
        except FileNotFoundError as exc:
            raise InvalidRequestError(str(exc)) from exc
        return forked, turn
