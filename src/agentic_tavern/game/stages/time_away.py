"""TASK-040.2: what the time away did to a place's things, on the turn the scene comes back to it.

The return restores what was left in the place exactly (TASK-037.2, TASK-053); this call, after the commit and before
the prose, says what the time away would have changed, each thing by its id with a reason (``places.time_changes``),
so the writer shows the place as it is now. It runs only on an arrival in a known place after ``AWAY_MINUTES`` or
more, with things there. A failure leaves the things as they were left."""

from typing import TYPE_CHECKING

from agentic_tavern.game import places as PL
from agentic_tavern.game import prompts as P
from agentic_tavern.game.enums import StepKind
from agentic_tavern.game.llm_schemas import TimeAway
from agentic_tavern.game.steps import TimeAwayStep
from agentic_tavern.game.transcript import step

if TYPE_CHECKING:
    from agentic_tavern.game.context import TurnContext
    from agentic_tavern.game.state import GameState

    from . import Turn

AWAY_MINUTES = (
    60  # below an hour little changes; step 0 counted 20 of 34 returns at an hour or more
)


def due(game: GameState) -> bool:
    """The scene came back this turn to a known place, after an hour or more, and things were left there that the
    arrival's list did not name (``PL.left_as_was``)."""
    p = PL.here(game)
    return (
        p is not None
        and p.arrived_turn == game.turn
        and p.previous_visit >= 0
        and p.away_minutes >= AWAY_MINUTES
        and bool(PL.left_as_was(game))
    )


async def run(game: GameState, ctx: TurnContext, turn: Turn) -> None:  # noqa: ARG001 - a stage
    if not due(game):
        return
    p = PL.here(game)
    assert p is not None  # noqa: S101 - due checked it
    try:
        async with step(game, StepKind.TIME_AWAY) as st:
            res = await ctx.planner.structured(
                stage="time_away",
                label="time away",
                system=P.system(game, P.TIME_AWAY_SYSTEM),
                user=P.time_away_user(game),
                output=TimeAway,
                trace=st.calls,
                temperature=0.2,
                session=game.game_id,
            )
            notes = PL.time_changes(game, res.changes, place_things=True)
            st.summary = "; ".join(notes) or "nothing changed"
            st.data = TimeAwayStep(
                place=p.id, away_minutes=p.away_minutes, changes=notes
            ).model_dump()
    except Exception:  # noqa: BLE001, S110 - the step shows the failure; the things stay as they were left
        pass
