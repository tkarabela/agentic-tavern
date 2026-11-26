"""TASK-045: a gauge at its floor is played (no LLM): the floor is an obligation until an accepted event plays it,
the director's run carries it as a required beat and its answer is checked, the adjudicator names the event that
plays it, a gauge that leaves the floor and comes back is open again, and the writer and the continuity check take
the floor as a fact of the scene. Above the floor, and on a card without gauges, nothing changes."""

import asyncio
import json

import pytest

from agentic_tavern.game import entities as E
from agentic_tavern.game import gauges as G
from agentic_tavern.game import prompts as P
from agentic_tavern.game import story
from agentic_tavern.game import writer as W
from agentic_tavern.game.enums import EntityKind, EntryKind, GaugeSource, GaugeStep
from agentic_tavern.game.llm_schemas import (
    AcceptedEvent,
    Adjudication,
    BeatCandidate,
    BeatSheet,
    DatedFloorDirectorTurn,
    DirectorTurn,
    FloorDirectorTurn,
    FlooredGaugedAdjudication,
    FloorPlayed,
    GaugedAdjudication,
    GaugeRuleCheck,
    PlayerAction,
    adjudication_output,
    director_output,
)
from agentic_tavern.game.migrations import load_game
from agentic_tavern.game.stages import Turn
from agentic_tavern.game.stages import director as director_stage
from agentic_tavern.game.stages.commit import commit
from agentic_tavern.game.state import Entry
from agentic_tavern.llm.client import json_schema, schema_hint
from agentic_tavern.models import CardAnalysis, SessionState
from tests.fakes import FakeLLM, models, sheet
from tests.test_gauges import DIRECTIVE, OPENING, displeased, orison

FLOOR = "the party cannot stay; someone collapses"
SEALS = "Abara seals her helmet and orders everyone back to the Magpie: there is nothing left here to breathe."


@pytest.fixture
def gauged(base_state: SessionState):
    """A game of a card with The Orison's two gauges, as in test_gauges."""
    base_state.analysis = CardAnalysis(
        gauges=orison(), style_directives=[DIRECTIVE, "Write tersely."]
    )
    return story.new_game(base_state, OPENING)


def to_floor(game) -> None:
    """O₂ from 3 % to its floor by an accepted event (the crossing), and the director has seen it."""
    G.edit(game, "o2", 3)
    game.turn = 10
    commit(game, {}, displeased(game))
    assert G.value(game, "o2") == 0
    G.director_ran(game)
    game.last_director_turn = 10


def played(game, event: str = SEALS) -> Adjudication:
    """A beat that plays the floor: its event accepted and named in floor_played."""
    return FlooredGaugedAdjudication(
        accepted_events=[AcceptedEvent(description=event, actor_ids=["lucy"])],
        gauge_rules=[GaugeRuleCheck(id="o2", happened=False)],
        floor_played=[FloorPlayed(id="o2", event=event)],
        beat_sheet=sheet(),
        turn_summary="They seal up.",
    )


def beat(description: str, floor_beat: str = "") -> FloorDirectorTurn:
    return FloorDirectorTurn(
        candidates=[
            BeatCandidate(description="a quiet talk"),
            BeatCandidate(description=description),
        ],
        chosen_index=1,
        floor_beat=floor_beat,
    )


# --- TASK-045.1: the floor is an obligation until it is discharged ----------------------------------------------


def test_a_gauge_at_its_floor_is_open_until_played(gauged):
    assert G.open_floors(gauged) == []  # 100 %: no floor
    to_floor(gauged)
    assert [d.id for d, t in G.open_floors(gauged)] == ["o2"]
    assert G.open_floors(gauged)[0][1].direction == FLOOR


def test_the_director_runs_with_a_required_beat_while_the_floor_waits(gauged):
    to_floor(gauged)
    gauged.turn = 11
    assert G.director_reason(gauged) == ""  # it ran at turn 10
    gauged.turn = 12
    assert G.director_reason(gauged) == f"O₂ is at its floor: {FLOOR}"
    text = P.director_user(gauged, PlayerAction(summary="x"), G.director_reason(gauged))
    assert (
        f"REQUIRED BEAT — O₂ is at its floor (0%) and what it means has not been played yet: {FLOOR}"
        in text
    )
    assert (
        "The reading is true: no beat doubts it" in text and "In floor_beat, copy the words" in text
    )
    assert director_output(dated=False, floor=True) is FloorDirectorTurn
    assert director_output(dated=True, floor=True) is DatedFloorDirectorTurn
    assert '"floor_beat"' in schema_hint(FloorDirectorTurn)


def test_the_director_s_answer_must_stage_the_floor_and_quote_it(gauged):
    to_floor(gauged)
    stages_it = (
        "The bay's air is finished: Abara rules helmets sealed, now, and turns them for the Magpie."
    )
    assert "floor_beat is empty" in G.floor_beat_problems(gauged, beat(stages_it))[0]
    quoted = beat(stages_it, floor_beat="Abara rules helmets sealed, now")
    assert G.floor_beat_problems(gauged, quoted) == []
    elsewhere = beat("a quiet talk about home", floor_beat="Abara rules helmets sealed, now")
    assert (
        "not words of the chosen beat's description" in G.floor_beat_problems(gauged, elsewhere)[0]
    )
    assert (
        "floor_beat is not" in G.floor_beat_problems(gauged, beat(stages_it, floor_beat="air"))[0]
    )


def test_the_director_stage_checks_the_floor_and_records_its_beat(gauged):
    to_floor(gauged)
    gauged.turn = 12
    checks: list[list[str]] = []

    class Checking(FakeLLM):
        async def structured(self, *, check=None, **kw):
            result = await super().structured(
                **kw
            )  # FakeLLM asserts the answer is of the schema asked
            checks.append(list(check(result)) if check else [])
            return result

    answer = beat(
        "The air is gone: Abara rules helmets sealed.", floor_beat="Abara rules helmets sealed"
    )
    planner = Checking({"director": [answer]})
    entry = Entry(id=0, seq=0, turn=gauged.turn, kind=EntryKind.PLAYER)
    turn = Turn(text="hi", first=len(gauged.transcript), player_entry=entry)
    asyncio.run(director_stage.run(gauged, models(planner), turn))
    assert not [p for p in checks[0] if "floor" in p]
    step = gauged.transcript[-1].step
    assert step is not None and step.data["floor_beat"] == "Abara rules helmets sealed"
    assert "floor: Abara rules helmets sealed" in step.summary
    # an answer that does not stage it is shown back to the director with the floor (the client's retry)
    planner = Checking({"director": [beat("a quiet talk about home")]})
    gauged.turn = 14
    asyncio.run(director_stage.run(gauged, models(planner), turn))
    assert any(p.startswith("floor_beat is empty") for p in checks[1])


# --- TASK-045.2: what discharges it -----------------------------------------------------------------------------


def test_an_accepted_event_that_plays_the_floor_discharges_it(gauged):
    to_floor(gauged)
    gauged.turn = 12
    assert "AT ITS FLOOR, NOT PLAYED YET — O₂ (0%)" in G.planner_section(gauged, adjudicator=True)
    assert adjudication_output(dated=False, gauged=True, floor=True) is FlooredGaugedAdjudication
    assert '"floor_played"' in schema_hint(FlooredGaugedAdjudication)
    res = played(gauged)
    assert G.change_problems(gauged, res) == []
    step = commit(gauged, {}, res)
    assert "O₂'s floor played (T12.1)" in step.gauges
    entry = gauged.gauge_log[-1]
    assert entry.source == GaugeSource.PLAYED and entry.event_id == "T12.1" and entry.cause == SEALS
    assert G.value(gauged, "o2") == 0 and G.open_floors(gauged) == []
    gauged.turn = 20  # long after the director ran: the floor no longer calls it
    assert G.director_reason(gauged) == ""
    assert "Last changes: " in (text := G.planner_section(gauged, director=True))
    assert f"turn 12 its floor played (T12.1: {SEALS})" in text
    assert "REQUIRED BEAT" not in text and "NOT PLAYED YET" not in G.planner_section(
        gauged, adjudicator=True
    )
    assert (
        adjudication_output(dated=False, gauged=True, floor=bool(G.open_floors(gauged)))
        is GaugedAdjudication
    )
    # the floor stays in force: it is still played, only no longer required
    assert f"In force (at 0%): {FLOOR}" in text


def test_a_floor_named_without_its_event_or_not_waiting_is_refused(gauged):
    to_floor(gauged)
    res = played(gauged)
    res.floor_played[0].event = "Something else entirely happens here."
    assert (
        "floor_played[0]: o2: the event that plays its floor must be one of"
        in G.change_problems(gauged, res)[0]
    )
    notes = G.fix_changes(gauged, res)
    assert res.floor_played == [] and any(n.startswith("floor played refused (o2)") for n in notes)
    commit(gauged, {}, res)
    assert G.open_floors(gauged)  # still waiting
    res = played(gauged)
    res.floor_played[0].id = "hull"
    assert (
        "'hull' is no gauge at its floor still to be played (those are: o2)"
        in G.change_problems(gauged, res)[0]
    )


def test_a_gauge_that_leaves_the_floor_and_comes_back_is_required_again(gauged):
    to_floor(gauged)
    gauged.turn = 12
    commit(gauged, {}, played(gauged))
    assert G.open_floors(gauged) == []
    G.write(
        gauged,
        "o2",
        source=GaugeSource.ADJUDICATOR,
        delta=3,
        step=GaugeStep.SMALL,
        cause="a vent opens",
    )
    assert G.value(gauged, "o2") == 3 and G.open_floors(gauged) == []
    G.write(
        gauged,
        "o2",
        source=GaugeSource.ADJUDICATOR,
        delta=-3,
        step=GaugeStep.SMALL,
        cause="she shuts it",
    )
    assert [d.id for d, _ in G.open_floors(gauged)] == ["o2"]


def test_moving_off_the_floor_discharges_it(gauged):
    to_floor(gauged)
    G.write(
        gauged,
        "o2",
        source=GaugeSource.ADJUDICATOR,
        delta=3,
        step=GaugeStep.SMALL,
        cause="a vent opens",
    )
    assert G.open_floors(gauged) == [] and G.floors(gauged) == []


def test_old_saves_with_a_gauge_at_its_floor_load_and_wait_for_it(gauged):
    to_floor(gauged)
    raw = json.loads(gauged.model_dump_json())
    loaded = load_game(raw)  # a save of 0.4.21 has no played entries: its floor waits to be played
    assert [d.id for d, _ in G.open_floors(loaded)] == ["o2"]
    commit(gauged, {}, played(gauged))
    again = load_game(json.loads(gauged.model_dump_json()))
    assert again.gauge_log[-1].source == GaugeSource.PLAYED and G.open_floors(again) == []


# --- TASK-045.3: the prose does not deny it ---------------------------------------------------------------------


def test_the_writer_and_the_continuity_check_take_the_floor_as_a_fact(gauged):
    G.edit(gauged, "o2", 40)  # in force, above the floor: as before
    assert (
        G.writer_note(gauged)[0]
        == "In force now — show it in the prose: the air is thin: breath comes short"
    )
    assert G.critic_section(gauged) == ""
    before = P.continuity_user(gauged, "prose", sheet(), "hi", [], "")
    assert "IN FORCE" not in before
    to_floor(gauged)
    assert G.writer_note(gauged)[0].startswith(
        "O₂ at its floor, a fact of this scene — show it where the gauge measures (the breathable air aboard the "
        "Orison, which MARGUERITE controls), not where it does not"
    )
    assert (
        FLOOR in G.writer_note(gauged)[0]
        and "never deny it or doubt the reading" in G.writer_note(gauged)[0]
        and "the people here" not in G.writer_note(gauged)[0]
    )
    note = W.writer_messages(gauged, "I wait.", BeatSheet(outcome="You wait."))[-1]["content"]
    assert "where the gauge measures (the breathable air aboard the Orison" in note
    assert G.actor_section(gauged, "marguerite").endswith(
        f"Now (the breathable air aboard the Orison, which MARGUERITE controls), a true reading: {FLOOR}"
    )
    assert "where the gauge measures (the breathable air aboard the Orison" in G.planner_section(
        gauged, director=True
    )
    critic = P.continuity_user(gauged, "prose", sheet(), "hi", [], "")
    assert (
        "IN FORCE (the engine's gauges, facts of this scene: prose that shows them where the gauge measures"
        in critic
    )
    assert (
        f"- O₂ 0% (the breathable air aboard the Orison, which MARGUERITE controls), at its floor: {FLOOR}"
        in critic
    )
    assert (
        critic.index("SCENE (after this beat)")
        < critic.index("IN FORCE")
        < critic.index("PREVIOUS PROSE")
    )
    commit(
        gauged, {}, played(gauged)
    )  # played, and still standing there: still a fact of the scene
    assert "IN FORCE" in P.continuity_user(gauged, "prose", sheet(), "hi", [], "")


# --- nothing else changes ---------------------------------------------------------------------------------------


def test_without_a_floor_the_schemas_and_prompts_are_as_before(game, gauged):
    for model in (Adjudication, GaugedAdjudication, DirectorTurn):
        assert "floor" not in schema_hint(model) and "floor" not in json.dumps(json_schema(model))
    assert director_output(dated=False, floor=False) is DirectorTurn
    assert adjudication_output(dated=False, gauged=True) is GaugedAdjudication
    for g in (game, gauged):
        assert G.open_floors(g) == [] and G.critic_section(g) == ""
        assert "REQUIRED BEAT" not in P.director_user(
            g, PlayerAction(summary="x"), "periodic check"
        )
        assert "NOT PLAYED YET" not in P.adjudicator_user(g, PlayerAction(summary="x"), {})
    assert (
        G.floor_beat_problems(gauged, DirectorTurn(candidates=[BeatCandidate(description="x")]))
        == []
    )
    assert "floor_played" not in GaugedAdjudication(beat_sheet=sheet()).model_dump(
        exclude={"floor_played"}
    )


def aboard(game, place: str) -> None:
    """The scene in ``place``: 'orison' (a deck of the Orison), 'magpie' (the crew's tug) or 'cabin' (the tug's cabin,
    a place on its own, named as EXP-086's save has it)."""
    if E.get(game, "p90") is None:
        ship = E.add(game, EntityKind.PLACE, "the Orison", eid="p90")
        E.add(game, EntityKind.PLACE, "Deck 2", eid="p91").parent_id = ship.id
        E.add(game, EntityKind.PLACE, "the Magpie", eid="p92")
        E.add(game, EntityKind.PLACE, "The Magpie's cabin, clamped to the Orison", eid="p93")
    game.scene.place_id = {"orison": "p91", "magpie": "p92", "cabin": "p93"}[place]


def test_a_floor_where_the_people_are_not_waits_until_they_face_it_there(gauged):
    """EXP-087.F5: the Orison's O₂ at 0 while the crew sit in their own tug is the Orison's air, not theirs; the
    director is not made to stage it there, and every viewer is told whose air it is."""
    to_floor(gauged)
    d = G.get(gauged, "o2")
    assert d is not None
    aboard(gauged, "orison")
    home = G.measured_place(gauged, d)
    assert home is not None and home.id == "p90"
    assert G.away(gauged, d) == ""
    aboard(gauged, "magpie")
    assert (
        G.away(gauged, d) == ""
    )  # a place on its own the card never sends them to: not known, as before
    d.thresholds[-1].direction = FLOOR + ", or crawls back to the Magpie"
    assert G.away(gauged, d) == "the Magpie"
    aboard(gauged, "cabin")
    assert G.away(gauged, d) == "The Magpie's cabin, clamped to the Orison"
    gauged.turn = 12
    assert [x.id for x, _ in G.open_floors(gauged)] == ["o2"]  # still waiting
    assert G.required_floors(gauged) == [] and G.director_reason(gauged) == ""
    assert G.floor_beat_problems(gauged, beat("a quiet talk about home")) == []
    text = P.director_user(gauged, PlayerAction(summary="x"), "the player asks")
    assert "REQUIRED BEAT" not in text
    assert "AT ITS FLOOR, WHERE THE PEOPLE ARE NOT — O₂ (0%)" in text
    assert "the reading is true of the Orison, not of their air here" in text
    adj = G.planner_section(gauged, adjudicator=True)
    assert "AT ITS FLOOR, NOT PLAYED YET" not in adj
    assert "It is played when they go into the Orison and face it there, never from here" in adj
    assert "Leave it out of floor_played until then" in adj
    # EXP-087: the crew in their tug "played" the Orison's floor by saying whose zero it was
    assert "the people are in The Magpie's cabin" in G.change_problems(gauged, played(gauged))[0]
    assert "not of the air where you are (The Magpie's cabin" in G.actor_section(gauged, "lucy")
    note = G.writer_note(gauged)[0]
    assert "the people are in The Magpie's cabin" in note and "never put it on that air" in note
    assert "prose that puts the reading on the air there is an invented fact" in G.critic_section(
        gauged
    )
    aboard(gauged, "orison")  # back aboard: required again
    assert G.director_reason(gauged) == f"O₂ is at its floor: {d.thresholds[-1].direction}"
    assert "REQUIRED BEAT" in P.director_user(gauged, PlayerAction(summary="x"), "r")
    assert G.change_problems(gauged, played(gauged)) == []


def test_a_floor_crossed_where_the_people_are_not_says_so_in_its_alert(gauged):
    aboard(gauged, "cabin")
    d = G.get(gauged, "o2")
    assert d is not None
    d.thresholds[-1].direction = FLOOR + ", or crawls back to the Magpie"
    to_floor(gauged)
    G.edit(gauged, "o2", 3)
    gauged.gauge_alerts = []
    commit(gauged, {}, displeased(gauged))
    assert "The people are in The Magpie's cabin, clamped to the Orison" in gauged.gauge_alerts[0]
