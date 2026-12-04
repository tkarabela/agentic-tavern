"""The game loop: one player turn.

interpret -> [direct] -> schedule -> act -> adjudicate -> commit -> [time away] -> [outcome] -> write -> validate -> [promote]
-> [asks queued for the record lane]

Decision roles run on the *planner* model (JSON); the prose the player reads is written by the *writer* model
(plain text, streamed) from the Adjudicator's beat sheet. Every step is recorded as a ``step`` transcript entry
(with its LLM calls) so the UI can show the machinery between the story bubbles. Like the rest of the engine this
is pure with respect to persistence: callers save the state.
"""

from typing import TYPE_CHECKING

from agentic_tavern.models import PLAYER_ID

from . import knowledge as K
from . import prompts as P
from . import threads as TH
from . import writer as W
from .enums import ArcState, EntryKind
from .ids import resolve
from .narration import write_prose
from .stages import (
    Stage,
    Turn,
    actors,
    adjudicator,
    asks,
    commit,
    director,
    interpreter,
    outcome,
    promote,
    scheduler,
    time_away,
    validate,
)
from .state import VERSION
from .transcript import add, audience

if TYPE_CHECKING:
    from .context import TurnContext
    from .llm_schemas import UnshownEvent
    from .state import GameState


def _prose_audience(game: GameState, turn: Turn) -> list[str]:
    """Who may read this turn's prose later (actors' transcripts). It narrates everything the player perceived, so
    with a whisper or a private event in it, only those who shared all of it; the rest know the public part from
    their ledger events."""
    everyone = audience(game)
    shared = set(everyone)
    if turn.action.private_speech.strip():
        shared &= {*turn.action.private_to_ids, PLAYER_ID}
    for ev in turn.res.accepted_events:
        knowers = {*resolve(game, ev.witness_ids), *resolve(game, ev.actor_ids)}
        if not ev.public and PLAYER_ID in knowers:  # private, and narrated in the prose
            shared &= knowers
    return [c for c in everyone if c in shared or c == PLAYER_ID]


def _beat_facts(game: GameState) -> list[str]:
    """This beat's events for the continuity check, by id (TASK-060); one the player does not know is marked so."""
    return [
        f"[{e.id}] {e.description}" + ("" if K.player_knows(e) else f" {P.NOT_PERCEIVED}")
        for e in K.beat_events(game)
    ]


def _strike_unshown(game: GameState, ctx: TurnContext, unshown: list[UnshownEvent]) -> list[str]:
    """TASK-060: the events the final prose does not show in full are cut to what it shows, or leave the ledger and
    knowledge when it shows nothing of them; warnings for Validate."""
    if not unshown:
        return []
    if not ctx.game.strike_unshown_events:
        return [
            "Not shown in the prose, kept ([game] strike_unshown_events is off): "
            + "; ".join(f"{u.id} ({u.kind}: “{u.quote[:80]}”)" for u in unshown)
        ]
    turn_text = "\n".join(
        e.text
        for e in game.transcript
        if e.turn == game.turn and e.kind in (EntryKind.PLAYER, EntryKind.PROSE)
    )
    done, kept = K.strike(game, unshown, turn_text)
    fixed = [s for s in done if s.shown]
    struck = [s for s in done if not s.shown]
    out = []
    if fixed:
        out.append(
            f"Corrected {len(fixed)} event(s) to what the prose shows: "
            + "; ".join(f"{s.event.id} ({s.kind}: “{s.quote[:80]}” left out)" for s in fixed)
        )
    if struck:
        out.append(
            f"Struck {len(struck)} event(s) the prose does not show: "
            + "; ".join(f"{s.event.id} ({s.kind}: “{s.quote[:80]}”)" for s in struck)
        )
    if kept:
        out.append(
            "Not shown in the prose, kept (the correction is not the event cut down): "
            + "; ".join(f"{u.id} ({u.kind}: “{u.quote[:80]}”)" for u in kept)
        )
    return out


async def _write(game: GameState, ctx: TurnContext, turn: Turn) -> None:
    """The writer stage: the prose for the adjudicated beat sheet (and the chapter mark if the chapter ended)."""
    unshown: list[UnshownEvent] = []
    turn.warnings = await write_prose(
        game,
        ctx,
        turn.res.beat_sheet,
        player_text=W.strip_ooc(turn.text),
        facts=_beat_facts(game),
        audience=_prose_audience(game, turn),
        unshown=unshown,
    )
    turn.warnings += _strike_unshown(game, ctx, unshown)
    if game.arc_state == ArcState.AWAITING_CHOICE:
        add(
            game,
            EntryKind.CHAPTER,
            text=f"Chapter {game.chapter} complete"
            + (f" — {game.finale_ending}" if game.finale_ending else ""),
        )


async def _threads_named(game: GameState, _ctx: TurnContext, turn: Turn) -> None:
    """TASK-065.4: before the planners, a shelved thread the turn names is open again."""
    turn.reopened = TH.reopen_named(game, W.strip_ooc(turn.text))


STAGES: tuple[Stage, ...] = (
    interpreter.run,
    _threads_named,
    director.run,  # records a skipped step when no director is warranted
    scheduler.run,
    actors.run,
    adjudicator.run,
    commit.run,  # before writing, so a writer failure never loses the turn's state
    time_away.run,  # TASK-040.2: on a return, what the time away did to the place's things, before the prose
    outcome.run,  # 0.4.2: only on the turn the chapter ends
    _write,
    validate.run,
    promote.run,  # 0.4.1: after the prose, so it never delays it
    asks.queue,  # TASK-022: every few turns, after the prose; made in the record lane since TASK-084
)


# TASK-084: the stages that may run ahead, on a copy of the game, while the record lane of the turn before runs
# (``speculate``); they must be the first ones, and they must not read what the lane writes for their calls to be taken
AHEAD: tuple[Stage, ...] = (interpreter.run, _threads_named, director.run)


def _start(game: GameState, text: str) -> Turn:
    game.turn += 1
    game.version = VERSION
    return Turn(
        text=text,
        first=len(game.transcript),
        player_entry=add(game, EntryKind.PLAYER, text=text, audience=audience(game)),
    )


async def run_turn(game: GameState, text: str, ctx: TurnContext) -> None:
    turn = _start(game, text)
    for stage in STAGES:
        await stage(game, ctx, turn)
    game.current_step = ""


async def speculate(game: GameState, text: str, ctx: TurnContext) -> None:
    """TASK-084: the turn's first stages (``AHEAD``) on ``game``, a copy of the live game thrown away after, with a
    ``llm.speculation.Speculation`` recording: their calls are made ahead for the real turn to take. Stops quietly
    when the real turn starts (``speculation.ClosedError``) or a stage fails.

    With an asks build queued for the lane, only the interpreter runs ahead: the director reads the asks list the lane
    is about to change, so its call would not be taken (EXP-105's game: all 25 turns whose director call was not
    taken followed an asks build)."""
    stages = AHEAD[:2] if game.asks_due else AHEAD
    turn = _start(game, text)
    for stage in stages:
        await stage(game, ctx, turn)
