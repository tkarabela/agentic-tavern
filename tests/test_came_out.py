"""TASK-121.3 (no LLM): at each close one call lists what came out or was done in the ended chapter; the engine keeps
the lists as written, chapter by chapter, capped in code, and the arc planner reads them before the unfinished
milestones. TASK-121.2: the carry rule does not carry a milestone whose event has already happened."""

import asyncio
from typing import TYPE_CHECKING, cast

from agentic_tavern.game import budget as B
from agentic_tavern.game import prompts as P
from agentic_tavern.game import story
from agentic_tavern.game.enums import OPEN_MILESTONES, MilestoneStatus
from agentic_tavern.game.llm_schemas import ChapterCameOut, ChapterPlan, NarrationPlan
from agentic_tavern.game.state import CameOut
from agentic_tavern.game.story import keep_came_out
from agentic_tavern.llm.client import LLMError
from agentic_tavern.models import DirectorArc, Milestone, SceneSnapshot

from .fakes import FakeLLM, models, sheet

if TYPE_CHECKING:
    from agentic_tavern.game.context import TurnContext
    from agentic_tavern.llm.trace import LLMCall


class _Planner:
    def __init__(self, answer: ChapterCameOut | None) -> None:
        self.answer = answer
        self.asked: list[dict] = []

    async def structured(self, **kw):
        self.asked.append(kw)
        if self.answer is None:
            msg = "what came out: failed after 3 attempts"
            raise LLMError(msg)
        return self.answer


class _Ctx:
    def __init__(self, planner: _Planner) -> None:
        self.planner = planner


def _keep(game, answer: ChapterCameOut | None) -> _Planner:
    planner = _Planner(answer)
    trace: list[LLMCall] = []
    asyncio.run(keep_came_out(game, cast("TurnContext", _Ctx(planner)), trace, None))
    return planner


def _open(game) -> list[dict[str, str]]:
    return [
        m.model_dump(include={"id", "title", "summary", "completion_condition"})
        for m in game.arc.milestones
        if game.milestone_status.get(m.id, MilestoneStatus.PENDING) in OPEN_MILESTONES
    ]


def test_the_close_keeps_what_came_out_as_written_chapter_by_chapter(game):
    game.chapter = 1
    planner = _keep(
        game, ChapterCameOut(truths=["Corvin admitted the debt was his", "  ", "Ines met Ivo"])
    )
    asked = planner.asked[0]
    assert asked["stage"] == "came_out"
    assert asked["system"] == P.CAME_OUT_SYSTEM
    # the ended chapter as the direction call reads it, with the unfinished milestones; nothing kept before it
    assert asked["user"] == P.came_out_user([], P.ended_chapter_record(game), _open(game))
    assert asked["user"].startswith("ENDED ")
    first = [c.model_copy() for c in game.came_out]
    assert [(c.chapter, c.text) for c in first] == [
        (1, "Corvin admitted the debt was his"),
        (1, "Ines met Ivo"),
    ]
    game.chapter = 2
    planner = _keep(game, ChapterCameOut(truths=[f"thing {i}" for i in range(14)]))
    assert planner.asked[0]["user"].startswith(
        f"{P.CAME_OUT_EARLIER_HEAD}\n- (chapter 1) Corvin admitted the debt was his\n- (chapter 1) Ines met Ivo\n\nENDED "
    )
    assert game.came_out[:2] == first  # the same strings at every later close
    assert [c.text for c in game.came_out if c.chapter == 2] == [
        f"thing {i}" for i in range(P.CAME_OUT_A_CLOSE)
    ]
    game.chapter = 3
    _keep(game, None)  # a failed call adds nothing
    _keep(game, ChapterCameOut())  # nor an empty answer (a replay of an older recording)
    assert len(game.came_out) == 2 + P.CAME_OUT_A_CLOSE


def test_an_unfinished_milestone_found_happened_is_marked_and_not_shown_unfinished(game):
    ms = game.arc.milestones
    assert len(ms) >= 2
    first, second = ms[0].id, ms[1].id
    game.milestone_status[first] = MilestoneStatus.PENDING
    game.milestone_status[second] = MilestoneStatus.ACTIVE
    shown = _open(game)
    assert {m["id"] for m in shown} >= {first, second}
    planner = _keep(game, ChapterCameOut(truths=["x"], happened=[first, "no-such-id"]))
    assert f'"id": "{first}"' in planner.asked[0]["user"]  # it was shown the ids it may answer
    assert game.milestone_status[first] == MilestoneStatus.REACHED
    assert game.milestone_status[second] == MilestoneStatus.ACTIVE  # not named: untouched
    assert "no-such-id" not in game.milestone_status  # an id it was not shown is dropped
    unfinished = P.chapter_user(game).split("UNFINISHED MILESTONES OF THE ENDED CHAPTER:\n", 1)[1]
    unfinished = unfinished.split("\n\nITS POSSIBLE ENDINGS", 1)[0]
    assert f'"id": "{first}"' not in unfinished
    assert f'"id": "{second}"' in unfinished
    game.milestone_status[second] = MilestoneStatus.ACTIVE
    _keep(game, None)  # a failed call marks nothing
    assert game.milestone_status[second] == MilestoneStatus.ACTIVE


def test_the_direction_call_reads_the_same_ended_chapter(game):
    game.chapter = 2
    assert P.direction_user(game).endswith(P.ended_chapter_record(game))


def test_the_arc_planner_reads_it_before_the_unfinished_milestones(game):
    assert P.CAME_OUT_HEAD not in P.chapter_user(game)  # nothing kept yet: no section
    game.came_out = [
        CameOut(chapter=1, text="Thistle named the debt"),
        CameOut(chapter=2, text="The cable was laid"),
    ]
    text = P.chapter_user(game)
    section = f"{P.CAME_OUT_HEAD}\n- (chapter 1) Thistle named the debt\n- (chapter 2) The cable was laid\n\n"
    assert section in text
    assert text.index(section) + len(section) == text.index(
        "UNFINISHED MILESTONES OF THE ENDED CHAPTER:"
    )
    assert "never calls one unknown" in P.CAME_OUT_HEAD


def test_the_kept_list_is_capped_oldest_chapters_last_listed_first():
    words = "word " * 30
    kept = [CameOut(chapter=ch, text=f"c{ch}.{i} {words}") for ch in range(1, 9) for i in range(10)]
    left = P.capped_came_out(kept)
    assert B.tokens("\n".join(P.came_out_lines(left))) <= P.CAME_OUT_TOKENS
    by: dict[int, list[str]] = {}
    for c in left:
        by.setdefault(c.chapter, []).append(c.text.split()[0])
    assert by[1] == [
        f"c1.{i}" for i in range(P.CAME_OUT_A_CHAPTER)
    ]  # an old chapter keeps its first three
    assert len(by[8]) >= len(by[1])  # the oldest go first
    small = kept[:5]
    assert P.capped_came_out(small) == small


def test_the_carry_rule_does_not_carry_what_has_happened():
    rule = P.ARC_PLANNER_SYSTEM
    assert (
        "An unfinished milestone whose event has already happened, in the ended chapter or before it (a truth already "
        "told, a person already met, a thing already done), is not carried: it is done, though never marked."
    ) in rule
    assert rule.index("is not carried: it is done") < rule.index("carried_over_before")


class _Seen(FakeLLM):
    def __init__(self, outputs: dict[str, list]) -> None:
        super().__init__(outputs)
        self.users: dict[str, str] = {}

    async def structured(self, *, stage, label, system, user, output, trace, **kw):
        self.users[stage] = user
        return await super().structured(
            stage=stage, label=label, system=system, user=user, output=output, trace=trace, **kw
        )


def test_continue_story_keeps_it_before_the_plan_and_the_plan_reads_it(game):
    game.arc_state, game.finale_ending, game.turn = "awaiting_choice", "Lucy leaves", 5
    game.came_out = [CameOut(chapter=game.chapter - 1 or 1, text="Bae named the debt")]
    plan = ChapterPlan(
        title="Moonfall",
        previous_summary="Lucy left.",
        scene=SceneSnapshot(location="Moon"),
        arc=DirectorArc(premise="p2", milestones=[Milestone(id="m1", title="Land")]),
    )
    planner = _Seen(
        {
            "came_out": [ChapterCameOut(truths=["Lucy found the key"])],
            "arc_planner": [plan],
            "chapter_opening": [NarrationPlan(beat_sheet=sheet())],
        }
    )
    ended = game.chapter
    writer = FakeLLM({}, prose=['The moon. Lucy turns. "You came."'])
    asyncio.run(story.continue_story(game, models(planner, writer)))
    assert planner.calls.index("what came out") < planner.calls.index("plan next chapter")
    assert game.came_out[-1] == CameOut(chapter=ended, text="Lucy found the key")
    assert "Bae named the debt" in planner.users["arc_planner"]
    assert f"- (chapter {ended}) Lucy found the key" in planner.users["arc_planner"]
