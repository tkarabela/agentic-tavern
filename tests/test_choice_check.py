"""TASK-088.3: after the arc planner's answer, a check names each milestone, central question or ending that puts a
choice the player already made to them again, and the planner is asked once more with those named."""

import asyncio
from typing import TYPE_CHECKING, cast

from agentic_tavern.game import prompts as P
from agentic_tavern.game.llm_schemas import ChapterPlan, ChoiceCheck, ReopenedChoice
from agentic_tavern.game.story import choice_problems
from agentic_tavern.llm.client import LLMError
from agentic_tavern.models import DirectorArc, Ending, Milestone

if TYPE_CHECKING:
    from agentic_tavern.game.context import TurnContext
    from agentic_tavern.llm.trace import LLMCall


class _Planner:
    def __init__(self, answer: ChoiceCheck | None) -> None:
        self.answer = answer
        self.asked: list[dict] = []

    async def structured(self, **kw):
        self.asked.append(kw)
        if self.answer is None:
            msg = "choices kept: failed after 3 attempts"
            raise LLMError(msg)
        return self.answer


class _Ctx:
    def __init__(self, planner: _Planner) -> None:
        self.planner = planner


def _plan() -> ChapterPlan:
    return ChapterPlan(
        title="The Paper",
        previous_summary="Alex signed.",
        arc=DirectorArc(
            premise="p",
            central_question="Will Alex sign the paper?",
            milestones=[
                Milestone(id="c2m1", title="The Pen", completion_condition="he signs or refuses")
            ],
            possible_endings=[
                Ending(title="Let It Lapse", description="the paper goes back unsigned")
            ],
        ),
    )


def _ask(game, answer: ChoiceCheck | None) -> tuple[list[str], _Planner]:
    planner = _Planner(answer)
    trace: list[LLMCall] = []
    ctx = cast("TurnContext", _Ctx(planner))
    return asyncio.run(choice_problems(game, ctx, trace, P.chapter_ending(game), _plan())), planner


def test_a_reopened_choice_is_named_for_the_planner_to_fix(game):
    found = ChoiceCheck(
        choices_made=["Alex signed the label's paper (T105)"],
        reopened=[
            ReopenedChoice(where="the central question", choice="Alex signed", how="Will Alex sign")
        ],
    )
    problems, planner = _ask(game, found)
    assert problems == [
        (
            "the central question puts to the player again a choice already made (Alex signed). No milestone, central "
            "question or possible ending offers it again; the chapter asks what follows from it."
        )
    ]
    asked = planner.asked[0]
    assert asked["stage"] == "choice_check" and asked["output"] is ChoiceCheck
    assert asked["system"] == P.CHOICE_CHECK_SYSTEM
    # the evidence is how the arc planner's own input opens, then the plan's questions
    assert asked["user"].startswith("THE ENDING'S EVIDENCE:\n" + P.chapter_ending(game).strip())
    assert "CENTRAL QUESTION: Will Alex sign the paper?" in asked["user"]
    assert (
        "- 'The Pen': " in asked["user"]
        and "- 'Let It Lapse': the paper goes back unsigned" in asked["user"]
    )


def test_nothing_reopened_or_a_failed_check_leaves_the_plan(game):
    assert _ask(game, ChoiceCheck(choices_made=["Alex signed"]))[0] == []
    assert _ask(game, None)[0] == []


def test_the_arc_planner_input_opens_with_the_ending(game):
    assert P.chapter_user(game).startswith(P.chapter_ending(game) + "UNFINISHED MILESTONES")
