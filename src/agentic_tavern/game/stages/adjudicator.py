"""Adjudicator: rules on the player's action and the NPCs' proposals together, and writes the beat sheet the
writer narrates."""

from typing import TYPE_CHECKING

from agentic_tavern.game import prompts as P
from agentic_tavern.game.enums import StepKind
from agentic_tavern.game.llm_schemas import Adjudication
from agentic_tavern.game.transcript import step

if TYPE_CHECKING:
    from agentic_tavern.game.context import TurnContext
    from agentic_tavern.game.state import GameState

    from . import Turn


async def run(game: GameState, ctx: TurnContext, turn: Turn) -> None:
    async with step(game, StepKind.ADJUDICATOR) as st:
        res = await ctx.planner.structured(
            stage="adjudicator",
            label="adjudicate beat",
            system=P.system(game, P.ADJUDICATOR_SYSTEM),
            user=P.adjudicator_user(game, turn.action, turn.proposals, turn.exits),
            output=Adjudication,
            trace=st.calls,
            temperature=0.6,
            require=("beat_sheet.closing_hook",),
        )
        st.summary = (
            f"beat {res.beat_status} · {len(res.accepted_events)} events, {len(res.rejected)} rejected"
            + (" · scene closed" if res.scene_closed else "")
            + f" · {res.turn_summary}"
        )
        st.data = res.model_dump()
    turn.res = res
