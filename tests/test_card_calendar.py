"""TASK-034: the card's calendar as engine state (no LLM): the day, its events, the milestone check, the day turn, no
catch-up, and nothing changed for a card without one."""

import asyncio
import json

import pytest

from agentic_tavern.game import card_calendar as cal
from agentic_tavern.game import prompts as P
from agentic_tavern.game import scene_clock as SC
from agentic_tavern.game import story
from agentic_tavern.game import writer as W
from agentic_tavern.game.enums import ArcState, MilestoneStatus, OOCRequest
from agentic_tavern.game.llm_schemas import (
    ActorProposal,
    Adjudication,
    BeatCandidate,
    BeatSheet,
    ChapterPlan,
    DatedAdjudication,
    DatedChapterPlan,
    DatedDirectorTurn,
    DirectorTurn,
    MilestoneUpdate,
    PlayerAction,
    SceneUpdate,
)
from agentic_tavern.game.migrations import load_game
from agentic_tavern.game.planner_checks import (
    adjudication_problems,
    director_problems,
    fix_director,
)
from agentic_tavern.game.stages.commit import commit
from agentic_tavern.game.turn import run_turn
from agentic_tavern.game.world import apply_milestone_updates, behind_budget
from agentic_tavern.llm.client import json_schema, schema_hint
from agentic_tavern.models import (
    CalendarDay,
    CalendarEvent,
    CardAnalysis,
    CardCalendar,
    DatedDirectorPlan,
    DirectorArc,
    DirectorPlan,
    Milestone,
    MilestoneWeight,
    SessionState,
)
from tests.fakes import FakeLLM, models, sheet

CARD = (
    "The story follows a three-day arc. Each day has a morning, an afternoon and a night. Never skip a day, and "
    "never reveal a later day's events early.\n"
    "Monday: The hire. That night he visits Tommy's room and finds it tossed.\n"
    "Tuesday: Tommy's body is pulled out of the harbour. Hollis warns Marrin off, hard.\n"
    "Wednesday: Abigail tells Marrin that Tommy was at the Velvet Lamp."
)


def calendar() -> CardCalendar:
    return CardCalendar(
        days=[
            CalendarDay(
                name="Monday",
                events=[
                    CalendarEvent(text="The hire."),
                    CalendarEvent(
                        text="That night he visits Tommy's room and finds it tossed.", part="night"
                    ),
                ],
            ),
            CalendarDay(
                name="Tuesday",
                events=[
                    CalendarEvent(text="Tommy's body is pulled out of the harbour."),
                    CalendarEvent(text="Hollis warns Marrin off, hard."),
                ],
            ),
            CalendarDay(
                name="Wednesday",
                events=[
                    CalendarEvent(text="Abigail tells Marrin that Tommy was at the Velvet Lamp.")
                ],
            ),
        ],
        parts=["morning", "afternoon", "night"],
        rules=["Never skip a day, and never reveal a later day's events early."],
    )


@pytest.fixture
def dated(base_state: SessionState):
    """A game of a card with a three-day calendar, on Monday, its milestones dated."""
    base_state.analysis = CardAnalysis(calendar=calendar())
    assert base_state.scene is not None
    base_state.scene.time = "Monday, late afternoon"
    base_state.arc = DirectorArc(
        premise="p",
        milestones=[
            Milestone(id="m1", title="The hire", day=1, weight=MilestoneWeight.MAIN),
            Milestone(id="m2", title="The tossed room", day=1, weight=MilestoneWeight.MINOR),
            Milestone(id="m3", title="The body", day=2, weight=MilestoneWeight.MAIN),
            Milestone(id="m4", title="Abigail's news", day=3, weight=MilestoneWeight.MAIN),
        ],
    )
    return story.new_game(base_state, "first message")


def sleeps() -> PlayerAction:
    return PlayerAction(summary="sleeps", lets_time_pass=True)


def talks() -> PlayerAction:
    return PlayerAction(summary="talks")


# --- the state --------------------------------------------------------------------------------------------------


def test_a_card_without_a_calendar_has_none_and_its_milestones_no_day(game):
    assert game.calendar is None and cal.active(game) is None
    assert cal.turn_section(game) == "" and cal.plan_section(None, 0) == ""
    assert all(m.day == 0 for m in game.arc.milestones)


def test_a_game_starts_on_the_day_its_opening_names_and_names_it(base_state):
    base_state.analysis = CardAnalysis(calendar=calendar())
    assert base_state.scene is not None
    base_state.scene.time = "Tuesday morning"
    game = story.new_game(base_state, "first")
    assert game.calendar is not None and game.calendar_day == 1
    base_state.scene.time = "late afternoon"
    game = story.new_game(base_state, "first")
    assert game.calendar_day == 0 and game.scene.time == "Monday, late afternoon"


def test_a_calendar_without_days_is_none(base_state):
    base_state.analysis = CardAnalysis(calendar=CardCalendar())
    assert story.new_game(base_state, "first").calendar is None


def test_old_saves_load_without_a_calendar_and_play_as_before(game):
    raw = json.loads(game.model_dump_json())
    for key in ("calendar", "calendar_day", "calendar_played"):
        raw.pop(key)
    for m in raw["arc"]["milestones"]:
        m.pop("day")
    loaded = load_game(raw)
    assert loaded.calendar is None and loaded.calendar_day == 0 and loaded.calendar_played == {}
    assert cal.active(loaded) is None


def test_a_saved_game_keeps_its_calendar_and_milestone_days(dated):
    dated.calendar_played = {"d1e1": 3}
    loaded = load_game(json.loads(dated.model_dump_json()))
    assert loaded.calendar == dated.calendar and loaded.calendar_played == {"d1e1": 3}
    assert [m.day for m in loaded.arc.milestones] == [1, 1, 2, 3]


# --- the day a time names, and the day turn ----------------------------------------------------------------------


def test_the_day_a_time_names(dated):
    now = "Monday night"
    assert cal.day_of(dated, "Tuesday morning", now) == 1
    assert cal.day_of(dated, "the next morning", now) == 1
    assert cal.day_of(dated, "Morning, as you wake", now) == 1
    assert cal.day_of(dated, "dawn", now) == 1  # night, then dawn: the day has turned
    assert cal.day_of(dated, "Monday, near midnight", now) == 0
    assert cal.day_of(dated, "later that night", now) == 0
    assert cal.day_of(dated, "Sunday evening", now) == -1  # not a day of this calendar


def at(game, time: str) -> None:
    """Set the scene's time and the clock from it (TASK-042: the clock is the engine's)."""
    game.scene.time = time
    SC.start(game)


def until(when: str) -> Adjudication:
    return Adjudication(scene_update=SceneUpdate(elapsed="until", until=when))


def test_only_the_player_turns_the_day(dated):
    at(dated, "Monday night")
    hours = Adjudication(scene_update=SceneUpdate(elapsed="hours"))
    assert any(
        "hours pass only by their choice" in p
        for p in adjudication_problems(dated, {}, hours, talks())
    )
    assert not any(
        "elapsed" in p for p in adjudication_problems(dated, {}, until("Tuesday morning"), sleeps())
    )
    # without the player's skip the clock holds at the end of the night, however long the talk
    for _ in range(12):
        commit(dated, {}, Adjudication(scene_update=SceneUpdate(elapsed="an_hour")), talks())
    assert dated.calendar_day == 0 and dated.scene.time == "Monday, the small hours, before dawn"
    assert "the day turns only when the player sleeps" in P.public_scene(dated)


def test_the_day_turns_by_one_at_most(dated):
    at(dated, "Monday night")
    problems = SC.problems(dated, until("Wednesday morning"), sleeps())
    assert problems and "by one" in problems[0] and "Tuesday" in problems[0]
    commit(
        dated, {}, until("Wednesday morning"), sleeps()
    )  # past the retries: held to the next day
    assert dated.calendar_day == 1


def test_the_calendar_does_not_run_past_its_last_day(dated):
    dated.calendar_day = 2
    at(dated, "Wednesday night")
    assert "last day" in SC.problems(dated, until("the next morning"), sleeps())[0]
    commit(dated, {}, until("the next morning"), sleeps())
    assert dated.calendar_day == 2


def test_a_step_on_the_same_day_names_it(dated):
    commit(dated, {}, Adjudication(scene_update=SceneUpdate(elapsed="an_hour")), talks())
    assert dated.calendar_day == 0 and dated.scene.time == "Monday, early evening"


def test_the_player_sleeping_turns_the_day_by_one(dated):
    at(dated, "Monday night")
    changes = commit(dated, {}, until("Tuesday morning"), sleeps())
    assert dated.calendar_day == 1 and dated.scene.time == "Tuesday morning"
    assert changes.calendar and "the day turns: Tuesday (day 2 of 3)" in changes.calendar[0]
    # Monday's events were not played: they stay due, and come first
    assert [eid for eid, _, _ in cal.due(dated)] == ["d1e1", "d1e2", "d2e1", "d2e2"]
    assert "STILL DUE FROM AN EARLIER DAY" in cal.turn_section(dated)


# --- the events -----------------------------------------------------------------------------------------------------


def test_events_played_are_today_s_and_marked_before_the_day_turns(dated):
    res = Adjudication(calendar_played=["d1e2"])
    commit(dated, {}, res, talks())
    assert dated.calendar_played == {"d1e2": dated.turn}
    assert dated.calendar_day == 0


def test_an_event_the_skip_passes_over_stays_due(dated):
    # EXP-067 Result 9: on the player's skip the adjudicator listed the night's event the beat never staged
    dated.calendar_played = {"d1e1": 1}
    at(dated, "Monday evening")
    res = until("Tuesday morning")
    res.calendar_played = ["d1e2"]
    changes = commit(dated, {}, res, sleeps())
    assert dated.calendar_day == 1 and dated.calendar_played == {"d1e1": 1}
    assert next(eid for eid, _, _ in cal.due(dated)) == "d1e2"
    assert changes.calendar == [
        "the day turns: Tuesday (day 2 of 3); still due from before: d1e2",
        "passed over by the skip, still due: d1e2",
    ]


def test_a_later_day_s_event_is_never_played_early(dated):
    assert "Tuesday" in cal.played_problems(dated, ["d2e1"])[0]
    ids = ["d1e1", "d2e1", "zz"]
    assert cal.fix_played(dated, ids) and ids == ["d1e1"]
    commit(dated, {}, Adjudication(calendar_played=["d2e1"]))
    assert dated.calendar_played == {}


def test_when_today_s_events_are_played_the_director_steers_to_the_day_s_end(dated):
    dated.calendar_played = {"d1e1": 1, "d1e2": 2}
    section = cal.turn_section(dated)
    assert "TODAY'S EVENTS HAVE ALL BEEN PLAYED" in section and "Tuesday begins" in section
    assert "DUE TODAY" not in section


def test_the_section_shows_today_due_played_and_later(dated):
    dated.calendar_played = {"d1e1": 1}
    section = cal.turn_section(dated, adjudicator=True)
    assert "TODAY: Monday (day 1 of 3); each day has: morning, afternoon, night." in section
    assert "[d1e2] (night) That night he visits" in section and "PLAYED: d1e1" in section
    assert "NOT BEFORE THEIR DAY" in section and "- Tuesday (day 2): [d2e1]" in section
    assert "Never skip a day" in section and "calendar_played" in section


# --- milestones ------------------------------------------------------------------------------------------------------


def test_a_later_day_s_milestone_does_not_become_active_or_reached(dated):
    ups = [
        MilestoneUpdate(milestone_id="m3", status=MilestoneStatus.ACTIVE),
        MilestoneUpdate(milestone_id="m1", status=MilestoneStatus.REACHED),
        MilestoneUpdate(milestone_id="m4", status=MilestoneStatus.ABANDONED),  # may lapse
    ]
    apply_milestone_updates(dated, ups)
    assert dated.milestone_status["m3"] == MilestoneStatus.PENDING
    assert dated.milestone_status["m1"] == MilestoneStatus.REACHED
    assert dated.milestone_status["m4"] == MilestoneStatus.ABANDONED
    assert cal.update_problems(dated, ups[:1])
    dated.calendar_day = 1  # on Tuesday it may
    apply_milestone_updates(dated, ups[:1])
    assert dated.milestone_status["m3"] == MilestoneStatus.ACTIVE


def test_the_director_may_not_press_a_later_day_s_milestone(dated):
    d = DatedDirectorTurn(
        candidates=[BeatCandidate(description="the body surfaces", milestone_id="m3")],
        milestone_updates=[MilestoneUpdate(milestone_id="m3", status=MilestoneStatus.ACTIVE)],
    )
    problems = director_problems(dated, d, 0, talks())
    assert any("which belongs to Tuesday" in p for p in problems)
    assert any("milestone_updates sets m3 active" in p for p in problems)
    fixed = fix_director(dated, d)
    assert d.candidates[0].milestone_id == "" and not d.milestone_updates
    assert any("not before its day" in f for f in fixed)


def test_the_budget_presses_nothing_when_what_is_open_belongs_to_a_later_day(dated):
    dated.turn = dated.chapter_start_turn + 15
    assert behind_budget(dated, 20)
    for mid in ("m1", "m2"):
        dated.milestone_status[mid] = MilestoneStatus.REACHED
    assert not behind_budget(dated, 20)  # m3 and m4 wait for their day: no press, no catch-up


def test_the_finale_waits_for_its_climax_s_day(dated):
    for mid in ("m1", "m2", "m3"):
        dated.milestone_status[mid] = MilestoneStatus.REACHED
    dated.calendar_day = 1  # Tuesday; the climax m4 is Wednesday's
    commit(dated, {}, Adjudication(), talks(), chapter_turns=20)
    assert dated.arc_state == ArcState.ACTIVE
    dated.turn = dated.chapter_start_turn + 60  # the budget spent twice over: still no catch-up
    commit(dated, {}, Adjudication(), talks(), chapter_turns=20)
    assert dated.arc_state == ArcState.ACTIVE
    dated.calendar_day = 2
    commit(dated, {}, Adjudication(), talks(), chapter_turns=20)
    assert dated.arc_state == ArcState.FINALE


def test_the_planners_see_the_milestones_days(dated):
    action = talks()
    text = P.director_user(dated, action, "periodic check")
    assert '"day": "3 (Wednesday), not before its day"' in text
    assert "THE CARD'S CALENDAR" in text
    adj = P.adjudicator_user(dated, action, {})
    assert '"day": "1 (Monday)"' in adj and "calendar_played" in adj


def test_a_plan_dates_every_milestone_with_the_climax_last(dated):
    calendar_ = cal.active(dated)
    ms = [
        Milestone(id="a", title="A", day=2),
        Milestone(id="b", title="B", day=0),
        Milestone(id="c", title="C", day=1),
    ]
    problems = cal.plan_problems(calendar_, 1, ms)
    assert any("b ('B') has no calendar day" in p for p in problems)
    assert any("a day already past" in p for p in problems)
    assert any("the climax" in p for p in problems)
    assert cal.fix_plan(calendar_, 1, ms)
    assert [m.day for m in ms] == [2, 2, 2]
    assert not cal.plan_problems(calendar_, 1, ms)


# --- chapters ----------------------------------------------------------------------------------------------------------


def test_a_chapter_opens_on_the_next_day_only_when_today_s_events_are_played(dated):
    plan = DatedChapterPlan(title="t")
    plan.scene.time = "Tuesday morning"
    story.apply_chapter(dated, plan)
    # Monday's events still due: the chapter stays on Monday, and the clock, which never goes back, takes up where
    # the last chapter left it (TASK-042)
    assert dated.calendar_day == 0 and dated.scene.time == "Monday, late afternoon"
    dated.calendar_played = {"d1e1": 1, "d1e2": 2}
    plan = DatedChapterPlan(title="t2")
    plan.scene.time = "morning"
    changes = story.apply_chapter(dated, plan)
    assert dated.calendar_day == 1 and dated.scene.time == "Tuesday morning"
    assert "the chapter opens on Tuesday (day 2 of 3)" in changes


def test_a_chapter_stays_on_today_when_the_plan_names_it(dated):
    # TASK-101: today's events are played, but the player has begun something today: the plan keeps the day
    dated.calendar_played = {"d1e1": 1, "d1e2": 2}
    plan = DatedChapterPlan(title="t")
    plan.scene.time = "Monday, late afternoon"
    changes = story.apply_chapter(dated, plan)
    assert dated.calendar_day == 0 and dated.scene.time == "Monday, late afternoon"
    assert not any("opens on" in c for c in changes)


def test_the_arc_planner_is_told_the_day_the_chapter_opens_on(dated):
    text = P.chapter_user(dated)
    assert "THE NEW CHAPTER OPENS ON MONDAY (events are still due today)" in text
    dated.calendar_played = {"d1e1": 1, "d1e2": 2}
    text = P.chapter_user(dated)
    # TASK-101: today or the next day, today when the player has begun something there
    assert (
        "THE NEW CHAPTER OPENS ON MONDAY OR TUESDAY (today's events have all been played)" in text
    )
    assert (
        "on Monday when the ended chapter's last turns leave the player in something begun there"
        in text
    )
    assert "Monday (day 1, today):" in text and "(played)" in text


# --- what the models are shown -----------------------------------------------------------------------------------------


def test_the_plain_schemas_show_no_calendar_fields():
    for model in (DirectorPlan, DirectorTurn, ChapterPlan, Adjudication, CardAnalysis):
        hint = schema_hint(model)
        assert '"day"' not in hint and "calendar" not in hint
        assert "calendar" not in json.dumps(json_schema(model))
        assert '"day"' not in json.dumps(json_schema(model))
    for model in (DatedDirectorPlan, DatedDirectorTurn, DatedChapterPlan):
        assert '"day": integer' in schema_hint(model)
        assert "day" in json.dumps(json_schema(model))
    assert '"calendar_played"' in schema_hint(DatedAdjudication)


def test_the_writer_is_not_shown_the_calendar(dated):
    beat = BeatSheet(outcome="You sit.")
    messages = W.writer_messages(dated, "I sit.", beat)
    text = " ".join(str(m["content"]) for m in messages)
    assert "Velvet Lamp" not in text and "harbour" not in text and "tossed" not in text


# --- extraction ----------------------------------------------------------------------------------------------------


def test_extraction_keeps_only_what_is_word_for_word_from_the_card():
    extracted = calendar()
    extracted.days[1].events.append(CalendarEvent(text="Hollis is found dead."))  # not the card's
    extracted.rules.append("Play slowly.")
    problems = cal.extraction_problems(extracted, CARD)
    assert len(problems) == 2 and "d2e3" in problems[0]
    cleaned = cal.clean(extracted, CARD)
    assert [len(d.events) for d in cleaned.days] == [2, 2, 1]
    assert cleaned.rules == ["Never skip a day, and never reveal a later day's events early."]
    assert not cal.extraction_problems(calendar(), CARD.replace("hard.", "hard. "))


def test_a_one_day_calendar_is_none():
    one = CardCalendar(days=[CalendarDay(name="Monday", events=[CalendarEvent(text="The hire.")])])
    assert cal.clean(one, CARD).days == []


def test_a_card_s_extension_calendar_is_read():
    from agentic_tavern.cards import normalize_card

    card = {
        "spec": "chara_card_v2",
        "data": {
            "name": "Leo",
            "extensions": {"agentic_tavern": {"calendar": calendar().model_dump()}},
        },
    }
    normalized = normalize_card(json.dumps(card), "leo.json")
    assert CardCalendar.model_validate(normalized.calendar) == calendar()


def test_ooc_skip_turns_the_day(dated):
    at(dated, "Monday night")
    skip = PlayerAction(summary="skip", ooc_request=OOCRequest.SKIP_TIME)
    assert not SC.problems(dated, until("Tuesday morning"), skip)
    commit(dated, {}, until("Tuesday morning"), skip)
    assert dated.calendar_day == 1


def test_a_whole_turn_on_a_calendar_card_asks_for_its_fields_and_turns_the_day(dated):
    at(dated, "Monday night")
    planner = FakeLLM(
        {
            "interpreter": [PlayerAction(summary="Kael sleeps", lets_time_pass=True)],
            "director": [
                DatedDirectorTurn(candidates=[BeatCandidate(description="the night passes")])
            ],
            "actor": [ActorProposal(intent="sleep"), ActorProposal(intent="sleep")],
            "adjudicator": [
                DatedAdjudication(
                    beat_sheet=sheet(),
                    turn_summary="Kael sleeps; Tuesday comes.",
                    calendar_played=["d1e2"],
                    scene_update=SceneUpdate(elapsed="until", until="Tuesday morning"),
                )
            ],
        }
    )
    writer = FakeLLM({}, prose=["Morning comes grey."], model="fake-writer")
    asyncio.run(run_turn(dated, "I sleep.", models(planner, writer)))
    # the night the skip passes over plays nothing: d1e2 stays due (EXP-067 Result 9)
    assert dated.calendar_day == 1 and dated.calendar_played == {}
    commit_step = next(e.step for e in dated.transcript if e.step and e.step.name == "commit")
    assert commit_step.data["calendar"] == [
        "the day turns: Tuesday (day 2 of 3); still due from before: d1e1, d1e2",
        "passed over by the skip, still due: d1e2",
    ]
