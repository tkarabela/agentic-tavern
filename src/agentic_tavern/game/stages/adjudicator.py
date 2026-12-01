"""Adjudicator: rules on the player's action and the NPCs' proposals together, and writes the beat sheet the
writer narrates."""

from typing import TYPE_CHECKING

from agentic_tavern.game import card_calendar as cal
from agentic_tavern.game import gauges as G
from agentic_tavern.game import held as H
from agentic_tavern.game import prompts as P
from agentic_tavern.game import scene_clock as SC
from agentic_tavern.game.budget import planner_budget
from agentic_tavern.game.enums import ArcState, FinaleAnswer, StepKind
from agentic_tavern.game.llm_schemas import Adjudication, FinaleRead, adjudication_output
from agentic_tavern.game.planner_checks import (
    adjudication_problems,
    fix_belongings,
    fix_early_climax,
    fix_finale,
    fix_objects,
    fix_read,
    fix_silent_lines,
    fix_witnesses,
)
from agentic_tavern.game.transcript import step
from agentic_tavern.game.world import climax, climax_resolved, question_put

from .actors import recall

if TYPE_CHECKING:
    from agentic_tavern.game.context import TurnContext
    from agentic_tavern.game.state import GameState
    from agentic_tavern.llm.trace import LLMCall

    from . import Turn


async def read_answer(
    game: GameState, ctx: TurnContext, turn: Turn, calls: list[LLMCall]
) -> FinaleRead | None:
    """What the player did with the finale's open question this turn, read in a small call of its own (0.4.x finale
    play-through, fifth run: as one line of the adjudicator's prompt a plain refusal was labelled none in 5 of 11
    games). None when there is no open question, or the call fails (the adjudicator's own label stands).

    The input is read against the question the player had heard (``turn.asked``, kept by the director stage before
    it ran): a beat that restages the question this turn does not hide the player's answer to it (TASK-013.2)."""
    asked = turn.asked or question_put(game)
    if (
        not ctx.game.finale_answer_read
        or asked is None
        or game.arc_state
        != ArcState.FINALE  # the director revised the arc: there is no question now
        or climax(game) is None
        or climax_resolved(game)
    ):
        return None
    try:
        read = await ctx.planner.structured(
            stage="answer",
            label="read the finale answer",
            system=P.system(game, P.ANSWER_READ_SYSTEM),
            user=P.answer_read_user(game, turn.action, turn.text, asked),
            output=FinaleRead,
            trace=calls,
            temperature=0.2,
            require=("answer",),
            session=game.game_id,
        )
    except Exception:  # noqa: BLE001 - the call is in the step's trace; the adjudicator labels it as before
        return None
    return read


def _held_marks(game: GameState, turn: Turn, res: Adjudication) -> list[str]:
    """TASK-013.3: the director's mark of the climax on a turn whose input may answer it waited for the read; it
    is applied now, after the read, unless the adjudicator has marked the climax itself (EXP-031, The Orison ch. 1:
    the director marked the climax reached on the answer turn, and the read never ran)."""
    top = climax(game)
    if top is None or game.arc_state != ArcState.FINALE:
        return []
    marks = [
        u for u in turn.held_marks if u.milestone_id == top.id
    ]  # not one of an arc revised since
    if not marks or any(u.milestone_id == top.id for u in res.milestone_updates):
        return []
    res.milestone_updates.extend(marks)
    return [f"applied the director's mark of the climax ({top.id}) after the answer read"]


def _fix_calendar(game: GameState, res: Adjudication) -> list[str]:
    """TASK-034: what the calendar's checks still find after the retry: no milestone of a later day moves, and only
    due events count as played (the day turns by the clock's rules: ``scene_clock.advance``)."""
    if cal.active(game) is None:
        return []
    return cal.fix_updates(game, res.milestone_updates) + cal.fix_played(game, res.calendar_played)


async def run(game: GameState, ctx: TurnContext, turn: Turn) -> None:
    # the present people introduced in play speak through the adjudicator: [nlp] memory recalls for them as for actors
    voiced = P.voiced_present(game)
    recalled = (
        (await recall(game, ctx, voiced, turn.action))[0] if ctx.nlp.memory and voiced else None
    )
    async with step(game, StepKind.ADJUDICATOR) as st:
        read = await read_answer(game, ctx, turn, st.calls)
        read_fixed = fix_read(read) if read is not None else []
        if read is not None and read.answer != FinaleAnswer.NONE:
            game.finale_reads[game.turn] = read
        facts = (  # TASK-067
            H.planner_block(
                game,
                [*H.action_texts(turn.action), *H.proposal_texts(turn.proposals)],
                cadence=ctx.facts.cadence,
            )
            if "adjudicator" in ctx.facts.prompts
            else None
        )
        system = P.system(
            game,
            H.with_rule(P.ADJUDICATOR_SYSTEM, H.ADJUDICATOR_ANCHOR, H.ADJUDICATOR_RULE)
            if facts
            else P.ADJUDICATOR_SYSTEM,
        )
        output = adjudication_output(  # TASK-034, TASK-036, TASK-045
            dated=cal.active(game) is not None,
            gauged=G.active(game) is not None,
            floor=bool(G.required_floors(game)),
        )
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
                budget=planner_budget(ctx, "adjudicator", system, output),
                read=read,
                facts=facts.section if facts else None,
            ),
            output=output,
            trace=st.calls,
            temperature=0.6,
            check=lambda r: adjudication_problems(game, turn.proposals, r, turn.action, read),
            session=game.game_id,
        )
        fixed = (
            read_fixed
            + fix_silent_lines(game, turn.proposals, res)
            + fix_objects(res)
            + fix_witnesses(game, res)
            + fix_early_climax(game, res.milestone_updates)
            + _held_marks(game, turn, res)
            + fix_finale(game, res, turn.action, read)
            + fix_belongings(game, res, turn.action)
            + _fix_calendar(game, res)
            + G.fix_changes(game, res)  # TASK-036
            + SC.fix(game, res)
        )
        st.summary = (
            (f"answer {read.answer} · " if read is not None else "")
            + f"beat {res.beat_status} · {len(res.accepted_events)} events, {len(res.rejected)} rejected"
            + (" · scene closed" if res.scene_closed else "")
            + f" · {res.turn_summary}"
            + "".join(f" · {f}" for f in fixed)
        )
        # TASK-045: floor_played only while a floor waits, so the other steps are as before
        st.data = res.model_dump(exclude=None if res.floor_played else {"floor_played"})
        if facts:
            st.data["facts"] = facts.data.model_dump()
    turn.res = res
