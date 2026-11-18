"""Adjudicator: rules on the player's action and the NPCs' proposals together, and writes the beat sheet the
writer narrates."""

from typing import TYPE_CHECKING

from agentic_tavern.game import prompts as P
from agentic_tavern.game.budget import planner_budget
from agentic_tavern.game.enums import StepKind
from agentic_tavern.game.llm_schemas import Adjudication
from agentic_tavern.game.planner_checks import (
    adjudication_problems,
    fix_finale,
    fix_objects,
    fix_silent_lines,
    fix_witnesses,
)
from agentic_tavern.game.transcript import step

from .actors import recall

if TYPE_CHECKING:
    from agentic_tavern.game.context import TurnContext
    from agentic_tavern.game.state import GameState

    from . import Turn


async def run(game: GameState, ctx: TurnContext, turn: Turn) -> None:
    # the present people introduced in play speak through the adjudicator: [nlp] memory recalls for them as for actors
    voiced = P.voiced_present(game)
    recalled = (
        (await recall(game, ctx, voiced, turn.action))[0] if ctx.nlp.memory and voiced else None
    )
    async with step(game, StepKind.ADJUDICATOR) as st:
        system = P.system(game, P.ADJUDICATOR_SYSTEM)
        res = await ctx.planner.structured(
            stage="adjudicator",
            label="adjudicate beat",
            system=system,
            user=P.adjudicator_user(
                game,
                turn.action,
                turn.proposals,
                turn.exits,
                recalled,
                settings=ctx.game,
                nlp=ctx.nlp,
                budget=planner_budget(ctx, "adjudicator", system, Adjudication),
            ),
            output=Adjudication,
            trace=st.calls,
            temperature=0.6,
            check=lambda r: adjudication_problems(game, turn.proposals, r, turn.action),
            session=game.game_id,
        )
        fixed = (
            fix_silent_lines(game, turn.proposals, res)
            + fix_objects(res)
            + fix_witnesses(game, res)
            + fix_finale(game, res, turn.action)
        )
        st.summary = (
            f"beat {res.beat_status} · {len(res.accepted_events)} events, {len(res.rejected)} rejected"
            + (" · scene closed" if res.scene_closed else "")
            + f" · {res.turn_summary}"
            + "".join(f" · {f}" for f in fixed)
        )
        st.data = res.model_dump()
    turn.res = res
