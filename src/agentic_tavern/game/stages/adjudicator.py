"""Adjudicator: rules on the player's action and the NPCs' proposals together, and writes the beat sheet the
writer narrates."""

from typing import TYPE_CHECKING

from agentic_tavern.game import prompts as P
from agentic_tavern.game.budget import planner_budget
from agentic_tavern.game.enums import ArcState, FinaleAnswer, StepKind
from agentic_tavern.game.llm_schemas import Adjudication, FinaleRead
from agentic_tavern.game.planner_checks import (
    adjudication_problems,
    fix_belongings,
    fix_early_climax,
    fix_finale,
    fix_objects,
    fix_silent_lines,
    fix_witnesses,
)
from agentic_tavern.game.transcript import step
from agentic_tavern.game.world import climax, climax_resolved

from .actors import recall

if TYPE_CHECKING:
    from agentic_tavern.game.context import TurnContext
    from agentic_tavern.game.state import GameState
    from agentic_tavern.llm.trace import LLMCall

    from . import Turn


def reads_answer(game: GameState) -> bool:
    """The finale's question is open and was put to the player before this turn: their input may answer it. A turn
    on which the player moves on is read too (the sixth finale run: The Orison ch. 2 refused and walked out in one
    input, and the re-frame for the move skipped the read)."""
    return (
        game.arc_state == ArcState.FINALE
        and game.finale_staged
        and climax(game) is not None
        and not climax_resolved(game)
        and game.climax_put_turn != game.turn
    )


async def read_answer(
    game: GameState, ctx: TurnContext, turn: Turn, calls: list[LLMCall]
) -> FinaleRead | None:
    """What the player did with the finale's open question this turn, read in a small call of its own (0.4.x finale
    play-through, fifth run: as one line of the adjudicator's prompt a plain refusal was labelled none in 5 of 11
    games). None when there is no open question, or the call fails (the adjudicator's own label stands)."""
    if not ctx.game.finale_answer_read or not reads_answer(game):
        return None
    try:
        read = await ctx.planner.structured(
            stage="answer",
            label="read the finale answer",
            system=P.system(game, P.ANSWER_READ_SYSTEM),
            user=P.answer_read_user(game, turn.action, turn.text),
            output=FinaleRead,
            trace=calls,
            temperature=0.2,
            require=("answer",),
            session=game.game_id,
        )
    except Exception:  # noqa: BLE001 - the call is in the step's trace; the adjudicator labels it as before
        return None
    if read.answer != FinaleAnswer.NONE:
        game.finale_reads[game.turn] = read
    return read


async def run(game: GameState, ctx: TurnContext, turn: Turn) -> None:
    # the present people introduced in play speak through the adjudicator: [nlp] memory recalls for them as for actors
    voiced = P.voiced_present(game)
    recalled = (
        (await recall(game, ctx, voiced, turn.action))[0] if ctx.nlp.memory and voiced else None
    )
    async with step(game, StepKind.ADJUDICATOR) as st:
        read = await read_answer(game, ctx, turn, st.calls)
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
                read=read,
            ),
            output=Adjudication,
            trace=st.calls,
            temperature=0.6,
            check=lambda r: adjudication_problems(game, turn.proposals, r, turn.action, read),
            session=game.game_id,
        )
        fixed = (
            fix_silent_lines(game, turn.proposals, res)
            + fix_objects(res)
            + fix_witnesses(game, res)
            + fix_early_climax(game, res.milestone_updates)
            + fix_finale(game, res, turn.action, read)
            + fix_belongings(game, res, turn.action)
        )
        st.summary = (
            (f"answer {read.answer} · " if read is not None else "")
            + f"beat {res.beat_status} · {len(res.accepted_events)} events, {len(res.rejected)} rejected"
            + (" · scene closed" if res.scene_closed else "")
            + f" · {res.turn_summary}"
            + "".join(f" · {f}" for f in fixed)
        )
        st.data = res.model_dump()
    turn.res = res
