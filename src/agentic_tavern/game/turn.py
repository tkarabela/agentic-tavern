"""The game loop: one player turn.

interpret -> [direct] -> schedule -> act -> adjudicate -> commit -> [time away] -> [outcome] -> write -> validate -> [promote] -> [asks]

Decision roles run on the *planner* model (JSON); the prose the player reads is written by the *writer* model
(plain text, streamed) from the Adjudicator's beat sheet. Every step is recorded as a ``step`` transcript entry
(with its LLM calls) so the UI can show the machinery between the story bubbles. Like the rest of the engine this
is pure with respect to persistence: callers save the state.
"""

from typing import TYPE_CHECKING

from agentic_tavern.models import PLAYER_ID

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


async def _write(game: GameState, ctx: TurnContext, turn: Turn) -> None:
    """The writer stage: the prose for the adjudicated beat sheet (and the chapter mark if the chapter ended)."""
    turn.warnings = await write_prose(
        game,
        ctx,
        turn.res.beat_sheet,
        player_text=W.strip_ooc(turn.text),
        facts=[e.description for e in turn.res.accepted_events],
        audience=_prose_audience(game, turn),
    )
    if game.arc_state == ArcState.AWAITING_CHOICE:
        add(
            game,
            EntryKind.CHAPTER,
            text=f"Chapter {game.chapter} complete"
            + (f" — {game.finale_ending}" if game.finale_ending else ""),
        )


STAGES: tuple[Stage, ...] = (
    interpreter.run,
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
    asks.run,  # TASK-022: every few turns, after the prose
)


async def run_turn(game: GameState, text: str, ctx: TurnContext) -> None:
    game.turn += 1
    game.version = VERSION
    turn = Turn(
        text=text,
        first=len(game.transcript),
        player_entry=add(game, EntryKind.PLAYER, text=text, audience=audience(game)),
    )
    for stage in STAGES:
        await stage(game, ctx, turn)
    game.current_step = ""
