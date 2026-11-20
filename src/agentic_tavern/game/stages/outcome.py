"""How the chapter ended (0.4.2): written when the chapter ends, from the record of its last turns.

Until then ``finale_ending`` was the adjudicator's line from the turn the climax was settled, which took its wording
from the climax's condition rather than from what happened (devel/docs/experiments/0.4.x-chapter-pacing-live.md: wrong
in 6 of 9 chapters, with words the player never said and things that did not happen). That line is still kept while
the finale plays on; this step replaces it."""

from typing import TYPE_CHECKING

from agentic_tavern.game import prompts as P
from agentic_tavern.game.enums import ArcState, StepKind
from agentic_tavern.game.llm_schemas import ChapterOutcome
from agentic_tavern.game.planner_checks import outcome_problems
from agentic_tavern.game.steps import OutcomeStep
from agentic_tavern.game.transcript import step

if TYPE_CHECKING:
    from agentic_tavern.game.context import TurnContext
    from agentic_tavern.game.state import GameState

    from . import Turn


async def settle(game: GameState, ctx: TurnContext) -> None:
    """Write ``finale_ending`` from the record. A failure keeps the line there is: the chapter still ends."""
    provisional = game.finale_ending
    try:
        async with step(game, StepKind.OUTCOME) as st:
            res = await ctx.planner.structured(
                stage="outcome",
                label="chapter outcome",
                system=P.system(game, P.OUTCOME_SYSTEM),
                user=P.outcome_user(game),
                output=ChapterOutcome,
                trace=st.calls,
                temperature=0.2,
                require=("outcome",),
                check=lambda r: outcome_problems(game, r),
                session=game.game_id,
            )
            game.finale_ending = res.outcome.strip() or provisional
            st.summary = game.finale_ending
            st.data = OutcomeStep(outcome=game.finale_ending, provisional=provisional).model_dump()
    except Exception:  # noqa: BLE001 - the step shows the failure; the provisional line stands
        game.finale_ending = provisional


async def run(game: GameState, ctx: TurnContext, turn: Turn) -> None:  # noqa: ARG001 - a stage
    """After commit: a chapter that ended on this turn (the player left the scene, let time pass or asked for the
    end) gets its outcome before the prose and the chapter mark."""
    if game.arc_state == ArcState.AWAITING_CHOICE:
        await settle(game, ctx)
