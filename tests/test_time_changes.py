"""TASK-040: what time and the player's action do to things, by id with a reason. A return shows the time away
(040.1); on the arrival the time-away stage may change a thing left there or take it, by its id with a reason (040.2);
a thing taken to a listed place goes there (040.3); a carried thing changes on a step of an hour or more, or is dropped
for an action only when it was held (040.5); every other change is refused and noted."""

import asyncio
from typing import TYPE_CHECKING, Any, cast

from agentic_tavern.game import entities as E
from agentic_tavern.game import places as PL
from agentic_tavern.game import prompts as P
from agentic_tavern.game import scene_clock as SC
from agentic_tavern.game.enums import Elapsed, EntityKind
from agentic_tavern.game.llm_schemas import (
    AcceptedEvent,
    Adjudication,
    CarriedItem,
    SceneUpdate,
    TimeAway,
    TimeChange,
)
from agentic_tavern.game.stages import time_away
from agentic_tavern.game.stages.commit import commit
from tests.fakes import FakeLLM, models

if TYPE_CHECKING:
    from agentic_tavern.game.stages import Turn
    from agentic_tavern.game.state import GameState


def _go(game: GameState, *events: tuple[str, list[str]], **su: Any) -> Any:
    game.turn += 1
    return commit(
        game,
        {},
        Adjudication(
            accepted_events=[AcceptedEvent(description=d, actor_ids=a) for d, a in events],
            scene_update=SceneUpdate(**su),
        ),
    )


def _thing(game: GameState, name: str) -> str:
    return next(t.id for t in E.of_kind(game, EntityKind.ITEM) if t.name == name)


def _names(game: GameState, pid: str = "") -> list[str]:
    return [t.name for t in PL.things(game, pid or game.scene.place_id)]


def _left_in_the_kitchen(game: GameState, *, hours: int) -> tuple[str, str]:
    """A kitchen with a fresh apple and a brass key on the table, left for ``hours`` and returned to."""
    _go(game, location="the kitchen")
    kitchen = game.scene.place_id
    _go(game, objects=["a fresh apple on the table", "a brass key on the table"])
    _go(game, location="the cellar")
    for _ in range(hours):
        _go(game, elapsed=Elapsed.AN_HOUR)
    _go(game, place_id=kitchen)  # the arrival: the stored list comes back
    return kitchen, _thing(game, "a fresh apple on the table")


# --- time away (TASK-040.1) -----------------------------------------------------------------------------------------


def test_a_return_shows_the_time_away_beside_the_turn(game):
    _left_in_the_kitchen(game, hours=3)
    line = PL.planner_place(game)
    assert "Back here: last played at turn" in line
    assert "left about three hours ago" in line


def test_leaving_keeps_the_clock_s_minute(game):
    _go(game, location="the kitchen")
    kitchen = game.scene.place_id
    minute = SC.now(SC.of(game))
    _go(game, location="the yard")
    p = PL.place(game, kitchen)
    assert p is not None
    assert p.left_minute == minute


def test_a_skip_on_the_way_back_is_time_away(game):
    # EXP-088's Leo T18: the player skips to the next afternoon and is back at the diner on the same turn
    _go(game, location="the kitchen")
    kitchen = game.scene.place_id
    _go(game, location="the cellar")
    _go(game, place_id=kitchen, elapsed=Elapsed.AN_HOUR)
    assert "left about an hour ago" in PL.planner_place(game)


def test_the_time_away_does_not_grow_while_the_scene_stays(game):
    _left_in_the_kitchen(game, hours=3)
    for _ in range(2):
        _go(game, elapsed=Elapsed.AN_HOUR)
    assert "left about three hours ago" in PL.planner_place(game)


def test_a_save_from_before_shows_the_turn_only(game):
    kitchen, _ = _left_in_the_kitchen(game, hours=3)
    p = PL.place(game, kitchen)
    assert p is not None
    p.away_minutes = -1  # no minute kept: a place left before TASK-040
    line = PL.planner_place(game)
    assert "Back here: last played at turn" in line
    assert "ago" not in line


# --- a place's things on a return: the time-away stage (TASK-040.2, 040.3) ------------------------------------------


def _away(game: GameState, *changes: TimeChange, fail: bool = False) -> FakeLLM:
    """The time-away stage on the arrival turn, with the planner's answer ``changes`` (or a failing call)."""
    planner = FakeLLM(
        {"time_away": [RuntimeError("down") if fail else TimeAway(changes=list(changes))]}
    )
    asyncio.run(time_away.run(game, models(planner), cast("Turn", None)))
    return planner


def _step_notes(game: GameState) -> list[str]:
    st = next(e.step for e in reversed(game.transcript) if e.step and e.step.name == "time_away")
    return st.data["changes"]


def test_the_stage_changes_a_thing_by_its_id_with_a_reason(game):
    _, apple = _left_in_the_kitchen(game, hours=3)
    _away(
        game,
        TimeChange(id=apple, now="an apple, bruised and soft", reason="hours in a warm kitchen"),
    )
    assert "an apple, bruised and soft" in _names(game)
    assert "an apple, bruised and soft" in game.scene.notable_objects  # what the writer is shown
    assert "a brass key on the table" in _names(game)  # not named: kept as it was
    assert any(n.startswith("changed by time: a fresh apple") for n in _step_notes(game))
    assert E.get(game, apple) is not None  # it keeps its id


def test_a_thing_gone_has_its_reason(game):
    _, apple = _left_in_the_kitchen(game, hours=3)
    _away(game, TimeChange(id=apple, now="", reason="eaten by the cook"))
    t = E.get(game, apple)
    assert t is not None
    assert t.gone == "eaten by the cook"
    assert PL.where(game, apple) == PL.GONE


def test_a_gone_thing_written_as_a_word_is_gone_not_renamed(game):
    _, apple = _left_in_the_kitchen(game, hours=3)
    _away(game, TimeChange(id=apple, now="empty", reason="eaten by the cook"))
    assert PL.where(game, apple) == PL.GONE
    assert "empty" not in _names(game)


def test_a_thing_taken_to_a_listed_place_goes_there(game):
    _go(game, location="the lost property office")
    office = game.scene.place_id
    _, apple = _left_in_the_kitchen(game, hours=3)
    key = _thing(game, "a brass key on the table")
    _away(game, TimeChange(id=key, now="", reason="handed in by the cleaner", to=office))
    assert PL.where(game, key) == office
    assert PL.where(game, apple) == game.scene.place_id


def test_a_change_with_no_reason_is_refused(game):
    _, apple = _left_in_the_kitchen(game, hours=3)
    _away(game, TimeChange(id=apple, now="", reason=" "))
    assert "a fresh apple on the table" in _names(game)
    assert any("no reason" in n for n in _step_notes(game))


def test_the_stage_runs_only_on_a_return_after_an_hour_with_things_there(game):
    _go(game, location="the kitchen")
    kitchen = game.scene.place_id
    _go(game, objects=["a fresh apple on the table"])
    _go(game, location="the cellar")
    _go(game, place_id=kitchen)  # back within minutes
    assert not time_away.due(game)
    _go(game, location="the cellar")
    for _ in range(2):
        _go(game, elapsed=Elapsed.AN_HOUR)
    _go(game, place_id=kitchen)
    assert time_away.due(game)
    _go(game)  # the beat after the arrival: the stage has had its turn
    assert not time_away.due(game)
    _go(game, location="the attic")  # a new place: nothing was left there
    assert not time_away.due(game)


def _back_to_the_yard(game: GameState) -> tuple[str, str]:
    """A yard with a mare tied at the door and a full water trough, left overnight; the arrival's list names the mare
    (as the scene has her now), not the trough."""
    _go(game, location="the yard")
    yard = game.scene.place_id
    _go(game, objects=["a grey mare tied at the door", "a water trough, full"])
    _go(game, location="the inn")
    for _ in range(8):
        _go(game, elapsed=Elapsed.AN_HOUR)
    _go(game, place_id=yard, objects=["a grey mare tied at the door, breath smoking"])
    return _thing(game, "a grey mare tied at the door"), _thing(game, "a water trough, full")


def test_what_the_arrival_names_is_left_alone_by_the_time_away(game):
    # rung 3 (Thistle): the arrival's list kept the mare at the door, the prose showed her, and the stage took her off
    mare, trough = _back_to_the_yard(game)
    assert PL.fresh(game) == {mare}
    user = P.time_away_user(game)
    left = user.split("WHAT WAS LEFT HERE:")[1].split("THE SCENE SHOWS NOW")[0]
    assert f"[{trough}]" in left
    assert f"[{mare}]" not in left
    assert "a grey mare tied at the door" in user.split("THE SCENE SHOWS NOW")[1]
    _away(
        game,
        TimeChange(id=mare, now="", reason="ridden out"),
        TimeChange(id=trough, now="a water trough, skinned with ice", reason="a frosty night"),
    )
    assert PL.where(game, mare) == game.scene.place_id
    assert "a water trough, skinned with ice" in _names(game)
    assert any("the scene has it as it is now" in n for n in _step_notes(game))


def test_the_stage_is_not_due_when_the_arrival_names_everything_left(game):
    _go(game, location="the yard")
    yard = game.scene.place_id
    _go(game, objects=["a grey mare tied at the door"])
    _go(game, location="the inn")
    for _ in range(3):
        _go(game, elapsed=Elapsed.AN_HOUR)
    _go(game, place_id=yard, objects=["a grey mare tied at the door"])
    assert not time_away.due(game)
    _go(game)  # the beat after: the arrival's names no longer hold anything back
    assert PL.fresh(game) == set()


def test_the_planner_is_not_called_when_the_stage_is_not_due(game):
    _go(game, location="the kitchen")
    planner = _away(game)
    assert planner.calls == []


def test_a_failed_call_leaves_the_things_as_they_were_left(game):
    _left_in_the_kitchen(game, hours=3)
    before = _names(game)
    _away(game, fail=True)
    assert _names(game) == before


def test_the_adjudicator_never_changes_a_place_s_thing_by_time(game):
    _, apple = _left_in_the_kitchen(game, hours=3)
    changes = _go(game, time_changes=[TimeChange(id=apple, now="", reason="eaten")])
    assert "a fresh apple on the table" in _names(game)
    assert any("change by time on a return" in n for n in changes.scene)


def test_a_thing_elsewhere_is_not_changed(game):
    _go(game, location="the kitchen")
    _go(game, objects=["a fresh apple on the table"])
    apple = _thing(game, "a fresh apple on the table")
    _go(game, location="the cellar")
    _go(game)
    changes = _go(game, time_changes=[TimeChange(id=apple, now="", reason="eaten")])
    assert PL.where(game, apple) != PL.GONE
    assert any("not here or carried" in n for n in changes.scene)


# --- what the player carries (TASK-040.5) ----------------------------------------------------------------------------


def _carry(game: GameState, name: str, state: str = "") -> str:
    _go(game, player_gains=[CarriedItem(name=name, state=state)])
    return next(i.id for i in game.inventory if i.name == name)


def test_a_long_step_changes_what_the_player_carries(game):
    sandwich = _carry(game, "a ham sandwich in wax paper")
    changes = _go(
        game,
        elapsed=Elapsed.AN_HOUR,
        time_changes=[TimeChange(id=sandwich, now="", reason="eaten at lunch")],
    )
    assert all(i.id != sandwich for i in game.inventory)
    t = E.get(game, sandwich)
    assert t is not None
    assert t.gone == "eaten at lunch"
    assert any(n.startswith("gone: a ham sandwich") for n in changes.scene)


def test_a_carried_thing_changed_by_time_keeps_its_id(game):
    lantern = _carry(game, "a horn-paned lantern, lit")
    _go(
        game,
        elapsed=Elapsed.AN_HOUR,
        time_changes=[
            TimeChange(
                id=lantern, now="a horn-paned lantern, burned out", reason="burned all night"
            )
        ],
    )
    item = next(i for i in game.inventory if i.id == lantern)
    assert item.name == "a horn-paned lantern, burned out"


def test_a_short_step_does_not_change_a_thing_put_away(game):
    sandwich = _carry(game, "a ham sandwich in wax paper")
    changes = _go(game, time_changes=[TimeChange(id=sandwich, now="", reason="eaten")])
    assert any(i.id == sandwich for i in game.inventory)
    assert any("not held, no long step" in n for n in changes.scene)


def test_a_held_thing_is_dropped_for_the_action_on_a_short_step(game):
    cup = _carry(game, "a paper cup of beer, full", "in hand")
    key = _carry(game, "a brass door key")  # in a pocket: no state of holding
    changes = _go(
        game,
        ("You climb out through the window and drop to the lawn.", ["player"]),
        time_changes=[
            TimeChange(id=cup, now="", reason="dropped to climb out of the window"),
            TimeChange(id=key, now="", reason="dropped to climb out of the window"),
        ],
    )
    assert all(i.id != cup for i in game.inventory)
    assert any(i.id == key for i in game.inventory)  # never dropped for an action: it was not held
    assert any("not held, no long step" in n and "key" in n for n in changes.scene)


def test_a_held_thing_changed_by_the_action_is_still_held(game):
    # rung 3 (Katya): a full glass spilled half over a balustrade lost its 'in hand', so a later action could not drop it
    _go(game, location="the terrace")
    _go(game, player_gains=[CarriedItem(name="a glass of champagne", state="in hand")])
    glass = next(i.id for i in game.inventory if i.name == "a glass of champagne")
    _go(
        game,
        time_changes=[
            TimeChange(id=glass, now="a glass of champagne, half spilled", reason="a jump")
        ],
    )
    item = next(i for i in game.inventory if i.id == glass)
    assert item.name == "a glass of champagne, half spilled"
    assert item.state == "in hand"
    _go(game, time_changes=[TimeChange(id=glass, now="", reason="dropped on the stairs")])
    assert all(i.id != glass for i in game.inventory)


def test_a_carried_thing_not_named_is_kept(game):
    cup = _carry(game, "a paper cup of beer, full", "in hand")
    key = _carry(game, "a brass door key")
    _go(game, elapsed=Elapsed.AN_HOUR, time_changes=[TimeChange(id=cup, now="", reason="drunk")])
    assert any(i.id == key for i in game.inventory)


def test_no_time_changes_changes_nothing(game):
    _left_in_the_kitchen(game, hours=1)
    before = _names(game)
    inv = [i.model_dump() for i in game.inventory]
    _go(game)
    assert _names(game) == before
    assert [i.model_dump() for i in game.inventory] == inv
