"""TASK-046 (EXP-088.F2): the clock's game day that turns at dawn. A beat's own time passes the end of the night
(TASK-046.1: The Orison's galley had stood at 04:59 for 16 turns); 'the next morning' before dawn is the coming one,
not a day later (TASK-046.2: Katya's skip at 23:14 to 'just before five the next morning' had taken 1783 minutes).
No LLM."""

import json
from typing import TYPE_CHECKING

import pytest

from agentic_tavern.game import scene_clock as SC
from agentic_tavern.game import story
from agentic_tavern.game.llm_schemas import Adjudication, PlayerAction, SceneUpdate
from agentic_tavern.game.migrations import load_game
from agentic_tavern.game.stages.commit import commit
from agentic_tavern.models import (
    CalendarDay,
    CardAnalysis,
    CardCalendar,
    SessionState,
)

if TYPE_CHECKING:
    from agentic_tavern.game.state import GameState


def at(game: GameState, time: str) -> None:
    game.scene.time = time
    SC.start(game)


def beat(elapsed: str = "minutes") -> Adjudication:
    return Adjudication(scene_update=SceneUpdate(elapsed=elapsed))


def until(when: str) -> Adjudication:
    return Adjudication(scene_update=SceneUpdate(elapsed="until", until=when))


def talks() -> PlayerAction:
    return PlayerAction(summary="talks")


def skips() -> PlayerAction:
    return PlayerAction(summary="skips ahead", lets_time_pass=True)


def play(game: GameState, res: Adjudication, action: PlayerAction | None = None) -> None:
    game.turn += 1
    commit(game, {}, res, action or talks())


@pytest.fixture
def dated(base_state: SessionState) -> GameState:
    """A game of a card with a two-day calendar."""
    base_state.analysis = CardAnalysis(
        calendar=CardCalendar(days=[CalendarDay(name="Monday"), CalendarDay(name="Tuesday")])
    )
    return story.new_game(base_state, "first message")


# --- TASK-046.1: a beat passes the night's end ----------------------------------------------------------------------


def test_a_scene_played_through_the_small_hours_does_not_stand(game):
    """The Orison: a sealed galley at ten to five, four minutes a beat, never skipped."""
    at(game, "04:50")
    for _ in range(16):
        play(game, beat("minutes"))
    c = SC.of(game)
    assert SC.now(c) == 4 * 60 + 50 + 16 * 4  # every beat's minutes passed
    assert not any(s.held for s in c.steps)
    # past dawn the night runs on: the scene played through is not 'the next day'
    assert SC.day(c) == 0 and [s.night for s in c.steps].count(True) == 1 and c.steps[2].night
    assert game.scene.time == "05:54"
    # the player's sleep to the next morning turns it, once
    play(game, until("the next morning, 8 a.m."), skips())
    assert c.steps[-1].minutes == 26 * 60 + 6 and SC.day(c) == 1
    assert game.scene.time == "08:00, the next day"


def test_a_longer_step_still_waits_at_the_night_s_end_for_the_player(game):
    at(game, "Monday night")
    for _ in range(10):
        play(game, beat("an_hour"))
    c = SC.of(game)
    assert SC.day(c) == 0 and SC.night_ending(c) and c.steps[-1].held
    # a beat from there passes; where the label names the weekday, the day turns at dawn, so it stays true
    play(game, beat("a_while"))
    assert SC.day(c) == 1 and not c.steps[-1].held and not c.steps[-1].night
    assert game.scene.time.startswith("Tuesday")


def test_on_a_calendar_card_the_night_runs_on_and_the_day_stays(dated):
    at(dated, "Monday, 4:50 a.m.")
    for _ in range(10):
        play(dated, beat("minutes"))
    c = SC.of(dated)
    assert SC.now(c) == 4 * 60 + 50 + 40 and not any(s.held for s in c.steps)
    assert SC.day(c) == 0 and dated.calendar_day == 0 and c.steps[2].night
    assert dated.scene.time.startswith("Monday")
    # the player turns it, by one day
    play(dated, until("Tuesday morning"), skips())
    assert SC.day(c) == 1 and dated.calendar_day == 1 and dated.scene.time.startswith("Tuesday")


def test_an_old_save_keeps_its_days(game):
    """Steps saved before TASK-046 have no ``night``: each one past a dawn turned the day, as it did then."""
    at(game, "9:40 p.m.")
    play(game, until("the next morning"), skips())
    play(game, beat("minutes"))
    data = json.loads(game.model_dump_json())
    for s in data["clock"]["steps"]:
        s.pop("night")
    old = load_game(data)
    assert SC.day(SC.of(old)) == SC.day(SC.of(game)) == 1
    assert old.scene.time == game.scene.time


# --- TASK-046.2: 'the next morning' before dawn ---------------------------------------------------------------------


def test_the_next_morning_before_dawn_is_the_coming_one(game):
    """Katya: at 23:14, 'the next morning, the fish market, just before five' is in five hours and 43 minutes."""
    at(game, "11:14 p.m.")
    play(game, until("the next morning, the fish market, just before five"), skips())
    c = SC.of(game)
    assert c.steps[-1].minutes == 5 * 60 + 43


@pytest.mark.parametrize(
    ("now", "when", "minutes"),
    [
        ("11:14 p.m.", "the next morning, 8 a.m.", 8 * 60 + 46),  # after dawn: as before
        ("9:40 p.m.", "the next morning", 11 * 60 + 20),  # 'morning' alone is nine: as before
        (
            "2:00 a.m.",
            "the next morning, 8 a.m.",
            6 * 60,
        ),  # said in the small hours: this coming morning
        ("10:00 a.m.", "tomorrow at 4:30 a.m.", 18 * 60 + 30),
    ],
)
def test_the_next_morning_is_on_the_next_date(game, now, when, minutes):
    at(game, now)
    play(game, until(when), skips())
    assert SC.of(game).steps[-1].minutes == minutes


def test_a_chapter_the_next_morning_before_dawn_is_the_coming_one(game):
    at(game, "11:14 p.m.")
    SC.open_chapter(game, "the next morning", "4:57 a.m.")
    c = SC.of(game)
    assert c.steps[-1].minutes == 5 * 60 + 43 and SC.day(c) == 0


def test_a_chapter_two_days_on_still_takes_its_days(game):
    at(game, "11:14 p.m.")
    SC.open_chapter(game, "two days later", "9:00 a.m.")
    assert SC.day(SC.of(game)) == 2
