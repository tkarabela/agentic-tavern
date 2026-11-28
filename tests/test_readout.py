"""TASK-051: the readout beside a staged game's world equals the engine's own reading of it (the clock now and the
times set, the gauges, the calendar, the planners' sections), is sent with the world, and changes nothing."""

from typing import Any

from agentic_tavern.game import card_calendar as cal
from agentic_tavern.game import gauges as G
from agentic_tavern.game import readout, story
from agentic_tavern.game import scene_clock as SC
from agentic_tavern.game.llm_schemas import Adjudication, SceneUpdate
from agentic_tavern.game.stages.commit import commit
from agentic_tavern.game.state import Appointment, GameState
from agentic_tavern.models import CardAnalysis, SessionState
from tests.test_card_calendar import calendar
from tests.test_gauges import DIRECTIVE, OPENING, orison
from tests.test_store import client, services  # noqa: F401 - the API's fixtures


def _go(game: GameState, **su: Any) -> None:
    game.turn += 1
    commit(game, {}, Adjudication(scene_update=SceneUpdate(**su)))


def _played(base_state: SessionState) -> GameState:
    """A game with gauges and a calendar, three turns in: two places, things, a time set, O₂ at its floor."""
    base_state.analysis = CardAnalysis(
        gauges=orison(), style_directives=[DIRECTIVE], calendar=calendar()
    )
    assert base_state.scene is not None
    base_state.scene.time = "Monday, late afternoon"
    game = story.new_game(base_state, OPENING)
    _go(game, objects=["a dented helmet", "a torch"], elapsed="a_while")
    _go(game, location="the galley", elapsed="minutes")
    c = SC.of(game)
    c.appointments.append(Appointment(id="a1", what="the shuttle leaves", at=SC.now(c) + 90))
    c.appointments.append(Appointment(id="a2", what="the briefing", at=SC.now(c) - 30, done_turn=2))
    cal.mark_played(game, ["d1e1"])
    G.edit(game, "o2", 0)
    return game


def test_the_readout_is_the_engine_s_reading_and_changes_nothing(base_state):
    game = _played(base_state)
    before = game.model_dump_json()
    got = readout.of(game)
    assert game.model_dump_json() == before

    c = SC.of(game)
    assert got.clock is not None
    assert (got.clock.minute, got.clock.day, got.clock.label) == (
        SC.now(c),
        SC.day(c),
        SC.render(game, c),
    )
    assert got.clock.scene_minutes == SC.now(c) - c.scene_start
    assert [(a.id, a.when, a.done_turn) for a in got.appointments] == [
        ("a1", SC.when(game, c, c.appointments[0].at), -1),
        ("a2", SC.when(game, c, c.appointments[1].at), 2),
    ]

    o2 = next(g for g in got.gauges if g.id == "o2")
    d = G.get(game, "o2")
    assert d is not None
    assert (o2.value, o2.at_floor, o2.floor_open) == (0, True, True)
    assert o2.in_force == G.in_force(d, 0) and o2.in_force is not None
    assert [g.id for g in got.gauges] == [d.id for d in G.defs(game)]

    assert got.calendar is not None
    states = {e.id: (e.state, e.played_turn) for e in got.calendar.events}
    assert states["d1e1"] == ("played", game.calendar_played["d1e1"])
    assert states["d1e2"][0] == "due" and states["d2e1"][0] == "later"
    assert got.calendar.today_label == "Monday (day 1 of 3)"

    briefing = {b.key: b.text for b in got.briefing}
    assert briefing["clock"] == SC.planner_lines(game)
    assert briefing["gauges"] == G.planner_section(game, director=True)
    assert briefing["calendar"] == cal.turn_section(game)
    assert "galley" in briefing["place"].lower()


def test_the_readout_goes_with_the_world(client, services, base_state):  # noqa: F811 - the fixtures
    game = _played(base_state)
    services.storage.games.save(game)
    services.games._games.pop(game.game_id, None)
    view = client.get(f"/api/games/{game.game_id}").json()
    assert view["world"] is not None
    assert view["readout"]["clock"]["minute"] == SC.now(SC.of(game))
    assert [g["id"] for g in view["readout"]["gauges"]] == ["o2", "hull"]
    # GET always sends the world, and so the readout
    later = client.get(
        f"/api/games/{game.game_id}", params={"since": view["seq"], "epoch": view["epoch"]}
    ).json()
    assert later["readout"] == view["readout"]
