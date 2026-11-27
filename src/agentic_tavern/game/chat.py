"""A chat game (TASK-047): the raw chat is the game, and a turn is one streamed writer call whose request is built as
SillyTavern builds it (``agentic_tavern.chat``). Nothing is ingested: the game starts from the card's own text and
the persona's, and the chosen greeting is its first message.

The chat is the transcript's player and prose entries, in order; the step entry of each turn holds its call, so a
chat game is traced, replayed and forked as a staged one is. Undo and swipes restore the state from before the turn
(``sessions``), as in a staged game; an edit changes an entry's text in place and is recorded as a step of its own,
so a replay plays it where it happened.
"""

import random
import time
from typing import TYPE_CHECKING

from agentic_tavern.chat.persona import persona_text
from agentic_tavern.chat.preset import DEFAULT, Preset, load_preset
from agentic_tavern.chat.prompt import ChatLine, build, fit, macros_for
from agentic_tavern.models import PLAYER_ID
from agentic_tavern.util import local_time

from .enums import EntryKind, GameMode, StepKind, StepStatus
from .state import VERSION, ChatState, GameState, StepInfo
from .steps import ChatStep, EditStep
from .transcript import add, step, touch

if TYPE_CHECKING:
    from agentic_tavern.cards import NormalizedCard
    from agentic_tavern.models import SessionState
    from agentic_tavern.settings import Settings

    from .context import TurnContext
    from .state import Entry

STREAM_TOUCH_S = 0.3
STAGE = "chat"  # the writer call's stage (``[writer.roles.chat]`` sets its parameters)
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
        ChatLine("user" if e.kind == EntryKind.PLAYER else "assistant", e.text)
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

            def make(cut: int):  # noqa: ANN202 - chat.prompt.Built
                rng = random.Random()  # noqa: S311
                rng.setstate(rng_state)  # every size tried draws the same {{random}}
                return build(
                    preset,
                    chat.card,
                    chat.persona,
                    game.player.name,
                    lines,
                    cut=cut,
                    rng=rng,
                    seed=game.game_id,
                )

            built = fit(make, lines, settings.prompt_tokens, settings.cut_tokens, chat.cut)
            chat.cut = built.cut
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
            ).model_dump()
    except Exception as exc:
        failed = holder[0] if holder else add(game, EntryKind.SYSTEM)
        failed.kind, failed.streaming = EntryKind.SYSTEM, False
        failed.text = f"The writer failed: {type(exc).__name__}: {exc}"[:500]
        touch(game, failed)
        raise
    finally:
        game.current_step = ""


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
