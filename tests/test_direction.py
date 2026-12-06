"""TASK-091: at each chapter's close one call writes the direction above the chapters (the story's premise, central
question and possible endings, a line for each chapter so far, the next chapter's job), with the card's intent; the
arc planner plans under it, whole, and the director reads an extract in its chapter-static part."""

import asyncio
from typing import TYPE_CHECKING, cast

from agentic_tavern.game import budget as B
from agentic_tavern.game import prompts as P
from agentic_tavern.game import story
from agentic_tavern.game.llm_schemas import (
    ChapterLine,
    ChapterPlan,
    ChoiceCheck,
    NarrationPlan,
    PlayerAction,
    ReopenedChoice,
    StoryDirection,
)
from agentic_tavern.game.story import revised_direction
from agentic_tavern.llm.client import LLMError
from agentic_tavern.models import DirectorArc, Ending, Milestone, SceneSnapshot
from agentic_tavern.storage import GameStore

from .fakes import FakeLLM, models, sheet

if TYPE_CHECKING:
    from agentic_tavern.game.context import TurnContext
    from agentic_tavern.llm.trace import LLMCall


class _Planner:
    def __init__(self, answer: StoryDirection | None) -> None:
        self.answer = answer
        self.asked: list[dict] = []

    async def structured(self, **kw):
        self.asked.append(kw)
        if self.answer is None:
            msg = "the story's direction: failed after 3 attempts"
            raise LLMError(msg)
        return self.answer


class _Ctx:
    def __init__(self, planner: _Planner | _Checked) -> None:
        self.planner = planner


def _revise(
    game, answer: StoryDirection | None, terms=None
) -> tuple[StoryDirection | None, _Planner]:
    planner = _Planner(answer)
    trace: list[LLMCall] = []
    ctx = cast("TurnContext", _Ctx(planner))
    return asyncio.run(revised_direction(game, ctx, trace, terms)), planner


def _direction(**kw) -> StoryDirection:
    return StoryDirection(
        premise=kw.get("premise", "A courier in debt runs one last job."),
        central_question=kw.get("question", "Will Lucy buy her freedom or sell her friends?"),
        possible_endings=kw.get("endings", ["She pays and walks.", "She stays and fights."]),
        chapters=kw.get("chapters", [ChapterLine(chapter=1, line="The debt came due.")]),
        next_chapter=kw.get("job", "Make the price of walking away concrete."),
    )


def _intent(game) -> None:
    assert game.base.arc is not None
    game.base.arc.pacing_notes = "Keep the six days in order; do not foreshadow Tuesday on Monday."
    game.base.arc.themes = ["debt", "loyalty"]


def test_the_first_close_reads_the_cards_arc_and_intent(game):
    _intent(game)
    assert game.base.arc is not None
    game.base.arc.possible_endings = [Ending(title="Freedom", description="Lucy pays her way out")]
    found, planner = _revise(game, _direction(), ["the folder by noon (binds Bae)"])
    assert found == _direction()
    asked = planner.asked[0]
    assert asked["stage"] == "direction" and asked["system"] == P.DIRECTION_SYSTEM
    user = asked["user"]
    assert "THE CARD'S ARC" in user and "- Freedom: Lucy pays her way out" in user
    assert f"Central question: {game.base.arc.central_question}" in user
    assert f"{P.CARD_INTENT_HEAD}\nPacing: Keep the six days in order" in user
    assert "Themes: debt; loyalty" in user
    assert "the folder by noon (binds Bae)" in user  # how the chapter ended, with the open terms
    assert "YOUR LAST VERSION" not in user


def test_a_later_close_reads_its_last_version_with_the_intent(game):
    _intent(game)
    game.direction = _direction()
    game.direction.choices_made = ["Lucy refused the syndicate's offer (chapter 1)"]
    game.scene_summaries = ["an older chapter's scene", "Lucy met Bae at the docks"]
    game.chapter_first_scene, game.chapter = 1, 2
    _, planner = _revise(game, _direction(job="Next."))
    user = planner.asked[0]["user"]
    assert "YOUR LAST VERSION:\nChoices made:\n- Lucy refused the syndicate's offer" in user
    assert "\nPremise: A courier in debt" in user
    assert "Lucy refused" not in P.chapter_user(
        game
    )  # the call's own record, not the planner's section
    assert "- Chapter 1: The debt came due." in user and P.CARD_INTENT_HEAD in user
    assert "Scene 2: Lucy met Bae at the docks" in user
    assert "an older chapter's scene" not in user  # only the chapter that ended
    assert "The chapter that ended is number 2." in user
    assert "THE CARD'S ARC" not in user


def test_a_failed_call_or_an_empty_answer_keeps_the_version_before(game):
    assert _revise(game, None)[0] is None  # the first close: no direction yet
    game.direction = _direction()
    assert _revise(game, None)[0] == _direction()
    assert _revise(game, StoryDirection())[0] == _direction()  # a replay of an older recording


def test_the_direction_is_capped_the_oldest_chapter_lines_first():
    lines = [
        ChapterLine(chapter=i, line=f"Chapter {i} did a thing. " + "x " * 200) for i in range(1, 7)
    ]
    capped = P.capped_direction(_direction(chapters=lines))
    assert B.tokens("\n".join(P.direction_lines(capped))) <= P.DIRECTION_TOKENS
    assert capped.chapters[-1].chapter == 6 and capped.chapters[0].chapter > 1
    long = _direction(premise="word " * 900, chapters=lines[:1])
    capped = P.capped_direction(long)
    assert B.tokens("\n".join(P.direction_lines(capped))) <= P.DIRECTION_TOKENS
    assert capped.premise.endswith("…") and capped.chapters
    short = _direction()
    assert P.capped_direction(short) == short


def test_the_arc_planner_plans_under_the_whole_direction(game):
    _intent(game)
    assert P.DIRECTION_HEAD not in P.chapter_user(game)  # before the first close's call
    game.direction = _direction()
    text = P.chapter_user(game)
    assert f"{P.DIRECTION_HEAD}\nPremise: A courier in debt" in text
    assert "- She stays and fights." in text and "The next chapter's job: Make the price" in text
    assert P.CARD_INTENT_HEAD in text  # carried with each revision
    assert text.index(P.DIRECTION_HEAD) < text.index("UNFINISHED MILESTONES")
    rule = P.ARC_PLANNER_SYSTEM
    assert "THE STORY'S DIRECTION" in rule and "none requiring a specific player decision" in rule


def test_the_director_reads_an_extract_in_its_chapter_static_part(game):
    _intent(game)
    action = PlayerAction(summary="x")
    assert P.DIRECTION_EXTRACT_HEAD not in P.director_user(game, action, "scene start")
    game.direction = _direction(premise="word " * 400, job="job " * 400)
    text = P.director_user(game, action, "scene start")
    extract = P.direction_extract(game)
    assert extract in text and B.tokens(extract) <= P.DIRECTION_EXTRACT_TOKENS
    assert text.index(extract) < text.index("POSSIBLE ENDINGS:")  # beside the chapter's arc
    assert "Question: Will Lucy buy her freedom" in extract
    assert "She stays and fights." not in text  # not the endings, the chapter lines or the intent
    assert "The debt came due." not in text and P.CARD_INTENT_HEAD not in text


def test_the_card_intent_is_empty_without_notes_or_themes(game):
    assert game.base.arc is not None
    game.base.arc.pacing_notes, game.base.arc.themes = "", []
    assert P.card_intent(game) == ""
    game.base.arc.pacing_notes = "Turns 1-5: " + "slow " * 500
    assert B.tokens(P.card_intent(game)) <= P.CARD_INTENT_TOKENS + B.tokens(P.CARD_INTENT_HEAD) + 2


def test_continue_story_writes_the_direction_before_the_plan(game):
    game.arc_state, game.finale_ending, game.turn = "awaiting_choice", "Lucy leaves", 5
    plan = ChapterPlan(
        title="Moonfall",
        previous_summary="Lucy left.",
        scene=SceneSnapshot(location="Moon"),
        arc=DirectorArc(premise="p2", milestones=[Milestone(id="m1", title="Land")]),
    )
    planner = FakeLLM(
        {
            "direction": [_direction()],
            "arc_planner": [plan],
            "chapter_opening": [NarrationPlan(beat_sheet=sheet())],
        }
    )
    writer = FakeLLM({}, prose=['The moon. Lucy turns. "You came."'])
    asyncio.run(story.continue_story(game, models(planner, writer)))
    assert game.direction == _direction()
    assert planner.calls.index("the story's direction") < planner.calls.index("plan next chapter")
    assert "Premise: A courier in debt" in P.director_user(game, PlayerAction(summary="x"), "r")


def test_undo_takes_the_direction_back_with_the_snapshot(game, tmp_path):
    store = GameStore(tmp_path)
    store.save(game)
    store.snapshot(game)  # before turn 1
    game.turn = 1
    game.direction = _direction()
    store.save(game)
    loaded = store.load(game.game_id)
    assert loaded is not None and loaded.direction == _direction()
    previous = store.pop_snapshot(game)
    assert previous is not None and previous.direction is None


class _Checked:
    """The direction call runs its ``check`` on the answer, as ``LLMClient.structured`` does, and the check's own
    call is answered with ``found``."""

    def __init__(self, answer: StoryDirection, found: ChoiceCheck | None) -> None:
        self.answer, self.found = answer, found
        self.asked: list[dict] = []
        self.problems: list[str] | None = None

    async def structured(self, **kw):
        self.asked.append(kw)
        if kw["stage"] == "choice_check":
            if self.found is None:
                msg = "choices kept by the direction: failed after 3 attempts"
                raise LLMError(msg)
            return self.found
        self.problems = list(await kw["check"](self.answer))
        return self.answer


def _checked(game, answer: StoryDirection, found: ChoiceCheck | None) -> _Checked:
    planner = _Checked(answer, found)
    trace: list[LLMCall] = []
    asyncio.run(revised_direction(game, cast("TurnContext", _Ctx(planner)), trace, ["a term"]))
    return planner


def test_an_ending_that_reopens_a_choice_is_shown_back_to_fix(game):
    d = _direction(endings=["She pays and walks.", "She takes the syndicate's offer after all."])
    d.choices_made = ["Lucy refused the syndicate's offer (chapter 1)"]
    found = ChoiceCheck(
        choices_made=["Lucy refused the syndicate's offer"],
        reopened=[
            ReopenedChoice(
                where="ending 2", choice="Lucy refused the offer", how="takes it after all"
            )
        ],
    )
    planner = _checked(game, d, found)
    assert planner.problems == [
        (
            "ending 2 puts back as still open a choice already made (Lucy refused the offer). Drop that ending, or "
            "write it to follow from the choice; the central question is not one a choice has answered."
        )
    ]
    check = planner.asked[1]
    assert check["stage"] == "choice_check" and check["system"] == P.DIRECTION_CHECK_SYSTEM
    user = check["user"]
    assert (
        "THE CHOICES MADE SO FAR (as the direction lists them):\n- Lucy refused the syndicate's offer"
        in user
    )
    assert (
        P.chapter_ending(game, ["a term"]).strip() in user
    )  # the ended chapter's evidence, with the open terms
    assert "CENTRAL QUESTION: Will Lucy buy her freedom" in user
    assert "- ending 2: She takes the syndicate's offer after all." in user


def test_no_reopening_a_failed_check_or_an_empty_answer_leaves_the_direction(game):
    assert _checked(game, _direction(), ChoiceCheck(choices_made=["x"])).problems == []
    assert _checked(game, _direction(), None).problems == []
    empty = _checked(game, StoryDirection(), ChoiceCheck(choices_made=["x"]))
    assert (
        empty.problems == [] and len(empty.asked) == 1
    )  # nothing to check in a replay's empty answer


def test_the_cap_cuts_only_the_longest_parts_and_little_more_than_the_overflow():
    long = "The truth costs her the house. " * 80
    d = _direction(endings=["She pays and walks.", long, "She stays and fights."])
    capped = P.capped_direction(d)
    size = B.tokens("\n".join(P.direction_lines(capped)))
    assert P.DIRECTION_TOKENS - 20 <= size <= P.DIRECTION_TOKENS
    assert capped.possible_endings[0] == "She pays and walks." and capped.premise == d.premise
    assert capped.possible_endings[1].endswith("house.")  # at a sentence's end
