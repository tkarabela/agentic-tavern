"""A chat game (TASK-047): the raw chat is the game, and a turn is one streamed writer call whose request is built as
SillyTavern builds it (``agentic_tavern.chat``). Nothing is ingested: the game starts from the card's own text and
the persona's, and the chosen greeting is its first message.

The chat is the transcript's player and prose entries, in order; the step entry of each turn holds its call, so a
chat game is traced, replayed and forked as a staged one is. Undo and swipes restore the state from before the turn
(``sessions``), as in a staged game; an edit changes an entry's text in place and is recorded as a step of its own,
so a replay plays it where it happened.

TASK-048: with ``[chat] book`` on, the game keeps a book (``chat.book``). After the reply has streamed, the keeper (one
``[planner]`` call) folds the exchange into it; the next request carries the chapter's core in the World Info (before)
marker, frozen from one cut to the next, and the other entries in the scene or named at ``book_depth``. The book is in
the saved state, so undo, reroll and swipe take its changes with them; the player's own changes to it are steps, as
edits are.
"""

import asyncio
import random
import time
from typing import TYPE_CHECKING

from agentic_tavern.chat import keeper as K
from agentic_tavern.chat.book import (
    KINDS,
    STATUSES,
    BookEntry,
    Core,
    KeeperAnswer,
    ReviewAnswer,
    block,
    chosen,
    core_for,
    join,
    merge,
    newcomers,
)
from agentic_tavern.chat.persona import persona_text
from agentic_tavern.chat.preset import DEFAULT, Preset, load_preset
from agentic_tavern.chat.prompt import CHARS_PER_TOKEN, ChatLine, Injection, build, fit, macros_for
from agentic_tavern.models import PLAYER_ID
from agentic_tavern.util import local_time

from .enums import EntryKind, GameMode, StepKind, StepStatus
from .state import VERSION, ChatState, GameState, StepInfo
from .steps import BookStep, ChatStep, EditStep, KeeperStep
from .transcript import add, step, touch

if TYPE_CHECKING:
    from collections.abc import Mapping

    from agentic_tavern.cards import NormalizedCard
    from agentic_tavern.models import SessionState
    from agentic_tavern.settings import Settings

    from .context import TurnContext
    from .state import Entry

STREAM_TOUCH_S = 0.3
STAGE = "chat"  # the writer call's stage (``[writer.roles.chat]`` sets its parameters)
KEEPER = "keeper"  # the keeper's stage, on the [planner] route (``[planner.roles.keeper]``)
KEEPER_TEMPERATURE = 0.3
REVIEW = "review"  # the review's label, on the keeper's stage and route
CHAT_KINDS = (EntryKind.PLAYER, EntryKind.PROSE)
AUDIENCE = [PLAYER_ID]


def new_chat_game(
    base: SessionState, card: NormalizedCard, greeting: int = 0, *, game_id: str = "game"
) -> GameState:
    """A chat game of ``card`` for the player in ``base`` (a session with nothing ingested: the card's ids and the
    player), opening on ``greeting`` (0: the first message). Deterministic, no LLM; ``start_chat`` writes the
    greeting."""
    return GameState(
        game_id=game_id,
        title=f"{card.name} · {base.player.name}",
        created_at=local_time(),
        card_id=card.card_id,
        run_id=base.run_id,
        player=base.player,
        base=base,
        card_first_mes=card.greeting(greeting),
        greeting=greeting,
        version=VERSION,
        mode=GameMode.CHAT,
        chat=ChatState(card=card, persona=persona_text(base.player)),
    )


def _chat(game: GameState) -> ChatState:
    if game.chat is None:
        msg = "not a chat game"
        raise ValueError(msg)
    return game.chat


def _rng(game: GameState) -> random.Random:
    """What ``{{random}}`` draws from on this turn: the same on a reroll and in a replay."""
    return random.Random(f"{game.game_id}:{game.turn}")  # noqa: S311 - a story's dice, not a secret


async def start_chat(game: GameState, ctx: TurnContext | None = None) -> None:
    """The greeting as the chat's first message, its macros substituted (as SillyTavern does when a chat opens).
    A card with no greeting opens on the player's first message."""
    del ctx  # no call: the card's own text
    chat = _chat(game)
    m = macros_for(chat.card, chat.persona, game.player.name, _rng(game), game.game_id)
    text = m.base(game.card_first_mes)
    if text:
        add(game, EntryKind.PROSE, text=text, audience=AUDIENCE, speaker_ids=[])
    game.current_step = ""


def chat_lines(game: GameState) -> list[ChatLine]:
    """The chat so far, as the request sees it: the player's messages and the writer's, in order."""
    return [
        ChatLine("user" if e.kind == EntryKind.PLAYER else "assistant", e.text, e.turn)
        for e in game.transcript
        if e.kind in CHAT_KINDS and not e.streaming
    ]


def preset_for(settings: Settings) -> Preset:
    """The ``[chat] preset`` file, read on every turn as SillyTavern reads its preset (the engine's own without one);
    ``chat.preset.PresetError`` if it cannot be read."""
    path = settings.chat.preset_path(settings.paths.config)
    return DEFAULT if path is None else load_preset(path)


async def run_chat_turn(game: GameState, text: str, ctx: TurnContext) -> None:
    """The player's message, then the writer's reply to the chat: one streamed call (TASK-047.7)."""
    chat = _chat(game)
    game.turn += 1
    game.version = VERSION
    add(game, EntryKind.PLAYER, text=text, audience=AUDIENCE)
    writer = ctx.writer
    holder: list[Entry] = []
    try:
        async with step(game, StepKind.CHAT, title=f"Writer · {writer.config.model}") as st:
            preset = preset_for(ctx.settings)
            settings = ctx.settings.chat
            lines = chat_lines(game)
            rng_state = _rng(game).getstate()
            book = chat.book
            # TASK-048.3: what the writer is shown of the book this turn
            picked = (
                chosen(book, game.turn, [x.text for x in lines[-3:]], settings.book_tokens)
                if settings.book
                else []
            )
            cores: dict[int, Core] = {}

            def core_at(cut: int) -> Core | None:
                """TASK-048.4: the core block of a request cut at ``cut``: the frozen one while the cut stays, a new
                one at a new cut."""
                if not settings.book:
                    return None
                if cut not in cores:
                    if book.core is not None and book.core.cut == cut:
                        cores[cut] = book.core
                    else:
                        since = lines[cut].turn if cut < len(lines) else game.turn
                        cores[cut] = core_for(book, cut, since, settings.book_core_tokens)
                return cores[cut]

            def make(cut: int):  # noqa: ANN202 - chat.prompt.Built
                rng = random.Random()  # noqa: S311
                rng.setstate(rng_state)  # every size tried draws the same {{random}}
                core = core_at(cut)
                extra = newcomers(picked, core)
                injections = (
                    [Injection(block(extra), settings.book_depth, "system", "the book")]
                    if extra
                    else []
                )
                return build(
                    preset,
                    chat.card,
                    chat.persona,
                    game.player.name,
                    lines,
                    cut=cut,
                    injections=injections,
                    rng=rng,
                    seed=game.game_id,
                    world_before=core.text if core else "",
                )

            built = fit(make, lines, settings.prompt_tokens, settings.cut_tokens, chat.cut)
            chat.cut = built.cut
            core = core_at(built.cut)
            fresh_core = core is not None and core is not book.core
            if core is not None:
                book.core = core
            extra = newcomers(picked, core)
            entry = add(game, EntryKind.PROSE, text="", streaming=True, audience=AUDIENCE)
            holder.append(entry)
            last_touch = 0.0

            def on_delta(so_far: str) -> None:
                nonlocal last_touch
                entry.text = so_far
                now = time.perf_counter()
                if now - last_touch >= STREAM_TOUCH_S:
                    last_touch = now
                    touch(game, entry)

            reply = await writer.prose(
                stage=STAGE,
                label=STAGE,
                messages=built.messages,
                trace=st.calls,
                on_delta=on_delta,
                temperature=preset.temperature,
                max_tokens=settings.max_tokens or preset.max_tokens,
                sampling=preset.sampling(),
                session=game.game_id,
                clean=False,
            )
            entry.text, entry.streaming = reply, False
            entry.prompt = built.messages[-1]["content"] if built.messages else ""
            touch(game, entry)
            call = next((c for c in reversed(st.calls) if c.ok), None)
            st.summary = (
                f"{len(reply.split())} words · {len(built.messages)} messages · ~{built.tokens} tokens"
                + (f" · {built.cut} oldest left out" if built.cut else "")
                + (f" · book: {len(core.ids)} in the core, {len(extra)} at depth" if core else "")
                + (
                    f" · {call.cached_tokens} of {call.prompt_tokens} cached"
                    if call and call.prompt_tokens and call.cached_tokens is not None
                    else ""
                )
            )
            st.data = ChatStep(
                model=writer.config.model,
                preset=preset.name,
                preset_sha=preset.sha,
                messages=len(built.messages),
                tokens=built.tokens,
                cap=settings.prompt_tokens,
                cut=built.cut,
                injections=built.injections,
                core=[_name(book.get(i)) for i in core.ids] if core else [],
                core_tokens=int(len(core.text) / CHARS_PER_TOKEN) if core else 0,
                core_cut=fresh_core,
                book=[e.name for e in extra],
                book_tokens=sum(e.tokens() for e in extra),
            ).model_dump()
    except Exception as exc:
        failed = holder[0] if holder else add(game, EntryKind.SYSTEM)
        failed.kind, failed.streaming = EntryKind.SYSTEM, False
        failed.text = f"The writer failed: {type(exc).__name__}: {exc}"[:500]
        touch(game, failed)
        raise
    finally:
        game.current_step = ""
    if ctx.settings.chat.book:
        await keep(game, ctx)
        await review(game, ctx)


def _name(entry: BookEntry | None) -> str:
    return entry.name if entry else "?"


async def keep(game: GameState, ctx: TurnContext) -> None:
    """TASK-048.2: the keeper folds the exchanges not yet kept (at most ``keeper_turns``) into the book. One
    structured call on the [planner] route; a failure, or no answer in ``keeper_timeout_s``, leaves the book as it
    was, and the next turn's keeper reads what this one missed."""
    chat = _chat(game)
    book = chat.book
    settings = ctx.settings.chat
    lines = chat_lines(game)
    every = max(settings.keeper_every, 1)
    if game.turn % every:
        return
    first = max(book.kept_to + 1, game.turn - max(settings.keeper_turns, every) + 1, 0)
    passage = [x for x in lines if x.turn >= first]
    if not passage:
        return
    before = [x for x in lines if first - settings.keeper_context <= x.turn < first]
    planner = ctx.planner
    user, char = game.player.name, chat.card.name
    try:
        async with step(game, StepKind.KEEPER, title=f"Keeper · {planner.config.model}") as st:
            try:
                answer = await asyncio.wait_for(
                    planner.structured(
                        stage=KEEPER,
                        label=KEEPER,
                        system=K.system(chat.card, user, char),
                        user=K.user_message(book, passage, user, char, before=before),
                        output=KeeperAnswer,
                        trace=st.calls,
                        temperature=KEEPER_TEMPERATURE,
                        retries=1,
                        session=game.game_id,
                    ),
                    settings.keeper_timeout_s or None,
                )
            except TimeoutError:
                st.status = StepStatus.SKIPPED
                st.summary = f"no answer in {settings.keeper_timeout_s:g} s; the book is as it was"
                return
            source = "\n".join(x.text for x in lines)
            done = merge(
                book,
                answer,
                game.turn,
                source,
                player=[user],
                card_name=char,
                lines=[(x.turn, x.text) for x in lines],
            )
            st.summary = (
                f"{len(done.present)} in the scene · {len(done.added)} added · "
                f"{len(done.changed)} changed"
                + (f" · {len(done.refused)} refused" if done.refused else "")
                + f" · {len(book.entries)} in the book"
            )
            st.data = KeeperStep(
                model=planner.config.model,
                turns=sorted({x.turn for x in passage}),
                present=done.present,
                added=done.added,
                changed=done.changed,
                refused=done.refused,
                entries=len(book.entries),
            ).model_dump()
    except Exception:  # noqa: BLE001, S110 - the step shows the failure; the turn stands without the book's update
        pass
    finally:
        game.current_step = ""


async def review(game: GameState, ctx: TurnContext) -> None:
    """TASK-048.8: after every ``review_every``-th reply, one structured call reads the whole book against the last
    ``review_every`` exchanges, corrects the lines they left out of date or wrong, and names entries found to be one,
    which code joins. Bounded and caught as the keeper is: a failure leaves the book as it was."""
    settings = ctx.settings.chat
    every = settings.review_every
    chat = _chat(game)
    book = chat.book
    if every <= 0 or game.turn % every or not book.live():
        return
    lines = chat_lines(game)
    passage = [x for x in lines if x.turn > game.turn - every]
    if not passage:
        return
    planner = ctx.planner
    user, char = game.player.name, chat.card.name
    try:
        async with step(game, StepKind.KEEPER, title=f"Book review · {planner.config.model}") as st:
            try:
                answer = await asyncio.wait_for(
                    planner.structured(
                        stage=KEEPER,
                        label=REVIEW,
                        system=K.review_system(chat.card, user, char),
                        user=K.review_message(book, passage, user, char),
                        output=ReviewAnswer,
                        trace=st.calls,
                        temperature=KEEPER_TEMPERATURE,
                        retries=1,
                        session=game.game_id,
                    ),
                    settings.keeper_timeout_s or None,
                )
            except TimeoutError:
                st.status = StepStatus.SKIPPED
                st.summary = f"no answer in {settings.keeper_timeout_s:g} s; the book is as it was"
                return
            source = "\n".join(x.text for x in lines)
            done = merge(
                book,
                KeeperAnswer(entries=answer.entries),
                game.turn,
                source,
                player=[user],
                card_name=char,
                review=True,
            )
            joined = [join(book, s.keep, s.drop) for s in answer.same]
            st.summary = (
                f"{len(done.changed)} corrected · {sum(' joined into ' in j for j in joined)} joined"
                + (f" · {len(done.refused)} refused" if done.refused else "")
                + f" · {len(book.entries)} in the book"
            )
            st.data = KeeperStep(
                model=planner.config.model,
                turns=sorted({x.turn for x in passage}),
                changed=done.changed,
                refused=done.refused,
                entries=len(book.entries),
                review=True,
                joined=joined,
            ).model_dump()
    except Exception:  # noqa: BLE001, S110 - the step shows the failure; the turn stands without the review
        pass
    finally:
        game.current_step = ""


BOOK_TEXT = ("name", "about", "where", "lately", "kind", "status")
BOOK_FLAGS = ("pinned", "locked", "deleted")
_LOCKING = ("name", "about", "where", "lately")


def _checked(key: str, value: object) -> object:
    """A change the player may make to an entry, cleaned; ValueError if it is not one."""
    if key in BOOK_TEXT and isinstance(value, str):
        value = value.strip()
        allowed = {"kind": KINDS, "status": STATUSES}.get(key)
        if (key == "name" and not value) or (allowed and value not in allowed):
            msg = f"{key} cannot be {value!r}" + (
                f" (one of {', '.join(allowed)})" if allowed else ""
            )
            raise ValueError(msg)
        return value
    if key == "aliases" and isinstance(value, list):
        return [str(a).strip() for a in value if str(a).strip()]
    if key in BOOK_FLAGS and isinstance(value, bool):
        return value
    msg = f"cannot set {key!r} to {value!r}"
    raise ValueError(msg)


def edit_book(game: GameState, entry_id: int, changes: Mapping[str, object]) -> BookEntry:
    """TASK-048.7: the player changes an entry of the book: its text (which locks it against the keeper), its
    aliases, or a flag (pinned, locked, deleted). Recorded as a step, so a replay makes it where it was made.
    ValueError if the game is not a chat game, the entry is unknown or a change is not allowed."""
    book = _chat(game).book
    entry = book.get(entry_id)
    if entry is None:
        msg = f"no entry {entry_id} in the book"
        raise ValueError(msg)
    checked = {key: _checked(key, value) for key, value in changes.items()}
    applied: dict[str, object] = {}
    for key, value in checked.items():
        if getattr(entry, key) != value:
            setattr(entry, key, value)
            applied[key] = value
    if any(k in applied for k in (*BOOK_TEXT, "aliases")):
        entry.rev += 1
        entry.written = game.turn
        if "locked" not in checked and any(k in applied for k in _LOCKING):
            entry.locked = True
            applied["locked"] = True
    if applied:
        info = StepInfo(
            name=StepKind.BOOK,
            title=f"Book: {entry.name}",
            status=StepStatus.DONE,
            summary=", ".join(applied),
            data=BookStep(entry_id=entry_id, name=entry.name, changes=applied).model_dump(),
        )
        add(game, EntryKind.STEP, step=info)
    return entry


def editable(game: GameState, entry_id: int) -> Entry:
    """The chat message ``entry_id`` (ValueError if the game is not a chat game or the entry is not a message)."""
    _chat(game)
    entry = next((e for e in game.transcript if e.id == entry_id), None)
    if entry is None or entry.kind not in CHAT_KINDS or entry.streaming:
        msg = f"entry {entry_id} is not a message of the chat"
        raise ValueError(msg)
    return entry


def edit_message(game: GameState, entry_id: int, text: str) -> bool:
    """TASK-047.8: the player rewrites a message, theirs or the writer's; later turns are built on the new text. The
    edit is recorded as a step (the old text and the new), so a replay makes it where it was made. Returns False if
    the text did not change."""
    entry = editable(game, entry_id)
    if text == entry.text:
        return False
    before, entry.text = entry.text, text
    touch(game, entry)
    who = "your message" if entry.kind == EntryKind.PLAYER else "the reply"
    info = StepInfo(
        name=StepKind.EDIT,
        title=f"Edit of {who} (turn {entry.turn})",
        status=StepStatus.DONE,
        summary=f"{len(before.split())} → {len(text.split())} words",
        data=EditStep(entry_id=entry_id, before=before, after=text).model_dump(),
    )
    add(game, EntryKind.STEP, step=info)
    return True
