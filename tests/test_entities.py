"""TASK-035: the entity registry. The cascade (an exact id; an exact name or alias after normalising; nothing across
kinds, no partial match), the place a turn names by id or by a short name, the merge and its undo, the id checks,
the seeding from the card and old saves."""

import json
from typing import Any

from agentic_tavern.game import entities as E
from agentic_tavern.game import prompts as P
from agentic_tavern.game import story
from agentic_tavern.game.enums import EntityKind, EntitySource
from agentic_tavern.game.llm_schemas import (
    AcceptedEvent,
    Adjudication,
    BeatSheet,
    CarriedItem,
    DirectorTurn,
    Moment,
    NewPerson,
    PlayerAction,
    SameAs,
    SceneUpdate,
)
from agentic_tavern.game.migrations import load_game
from agentic_tavern.game.planner_checks import (
    adjudication_problems,
    director_problems,
    fix_director,
    unknown_id_problems,
)
from agentic_tavern.game.stages.commit import commit
from agentic_tavern.game.state import Entity, GameState
from agentic_tavern.models import CardAnalysis, NamedEntity, SessionState


def _go(game: GameState, **su: Any) -> None:
    game.turn += 1
    commit(game, {}, Adjudication(scene_update=SceneUpdate(**su)))


def _get(game: GameState, eid: str) -> Entity:
    e = E.get(game, eid)
    assert e is not None
    return e


# --- the cascade ---------------------------------------------------------------------------------------------------


def test_the_key_drops_case_articles_and_punctuation_only():
    assert E.key("The Standing Stone, common room") == E.key("standing stone common room")
    assert (
        E.key("Mira\N{RIGHT SINGLE QUOTATION MARK}s map case")
        == E.key("Mira's map-case")
        == "miras map case"
    )
    assert E.key("Café Noir") == E.key("cafe noir")
    # a place's whole string, never its head before a dash (EXP-068.F1)
    assert E.key("Orison — Deck 2, mess deck") != E.key("Orison — Deck 4, boiler room")
    assert E.key("the captain") != E.key("the captains")  # no partial match


def test_find_matches_inside_one_kind_and_never_partly(game):
    assert game.scene.place_id == "p1"
    assert E.find(game, EntityKind.PLACE, "the bar") == "p1"
    assert E.find(game, EntityKind.PLACE, "P1") == "p1"
    assert E.find(game, EntityKind.PLACE, "the bar upstairs") is None
    assert E.find(game, EntityKind.ITEM, "bar") is None  # another kind
    assert E.find(game, EntityKind.ITEM, "p1") is None
    assert E.find(game, EntityKind.CHARACTER, "Lucy") == "lucy"  # people keep their own rules
    E.add(game, EntityKind.PLACE, "Bar")  # two places under one name: ambiguous, so left apart
    assert E.find(game, EntityKind.PLACE, "bar") is None


# --- the place a turn names ----------------------------------------------------------------------------------------


def test_a_re_described_place_is_no_move(game):
    game.scene.time = "Late night"
    _go(game, location="Bar")  # its own name again
    _go(game, atmosphere="Louder now, the band has started")  # how it looks now
    assert game.scene.place_id == "p1"
    assert game.scene.notable_objects == ["a shard"]  # not cleared
    assert game.time_places == ["p1"]  # no step of the clock's count


def test_a_new_place_then_a_return_by_id(game):
    _go(game, location="Kael's flat")
    flat = game.scene.place_id
    assert (
        flat == "p2" and game.scene.location == "Kael's flat" and game.scene.notable_objects == []
    )
    _go(game, place_id="p1")
    assert game.scene.place_id == "p1" and game.scene.location == "Bar"
    _go(game, location="kael's flat")  # the short name written again joins by the cascade
    assert game.scene.place_id == flat
    assert len(E.of_kind(game, EntityKind.PLACE)) == 2
    assert [e.place_id for e in game.ledger] == [""]  # the seed event names no place


def test_events_record_where_they_happened(game):
    game.turn = 1
    commit(
        game,
        {},
        Adjudication(accepted_events=[AcceptedEvent(description="x", actor_ids=["player"])]),
    )
    assert (game.ledger[-1].place_id, game.ledger[-1].location) == ("p1", "Bar")


def test_an_unknown_place_id_is_refused_and_otherwise_said(game):
    res = Adjudication(scene_update=SceneUpdate(place_id="p9"))
    assert any("no listed place" in p and "p1 (Bar)" in p for p in unknown_id_problems(game, res))
    game.turn = 1
    step = commit(game, {}, res)
    assert game.scene.place_id == "p1" and step.unknown_ids == ["p9"]


# --- the merge -------------------------------------------------------------------------------------------------------


def test_the_newer_place_is_merged_into_the_older_and_a_snapshot_takes_it_back(game):
    before = game.model_copy(deep=True)
    _go(game, location="the back room")
    _go(game, location="the Bar's back room")
    assert game.scene.place_id == "p3"
    game.turn += 1
    step = commit(
        game, {}, Adjudication(same_as=[SameAs(id="p2", same_as="p3")])
    )  # either way round
    assert step.scene == ["same: the Bar's back room [p3] is the back room [p2]"]
    assert game.scene.place_id == "p2" and game.entity_merges == {"p3": "p2"}
    assert _get(game, "p3").id == "p2" and "the Bar's back room" in _get(game, "p2").aliases
    assert game.time_places == ["p1", "p2"]
    assert E.find(game, EntityKind.PLACE, "the bar's back room") == "p2"
    restored = GameState.model_validate(json.loads(before.model_dump_json()))
    assert restored.entity_merges == {} and len(E.of_kind(restored, EntityKind.PLACE)) == 1


def test_no_merge_across_kinds_or_of_unknown_ids(game):
    E.add(game, EntityKind.FACTION, "the Guild")
    res = Adjudication(same_as=[SameAs(id="f1", same_as="p1"), SameAs(id="p7", same_as="p1")])
    assert len(unknown_id_problems(game, res)) == 2
    game.turn = 1
    step = commit(game, {}, res)
    assert all(line.startswith("same_as not taken") for line in step.scene)
    assert game.entity_merges == {}


# --- the ids a planner names (TASK-035.4) -----------------------------------------------------------------------------


def test_an_invented_character_id_is_refused_with_the_ids_to_use(game):
    res = Adjudication(
        accepted_events=[
            AcceptedEvent(description="x", actor_ids=["colonel_smirnov"], witness_ids=["player"])
        ],
        beat_sheet=BeatSheet(
            moments=[Moment(who="the archivist", does="looks up"), Moment(who="finch_2")]
        ),
    )
    problems = adjudication_problems(game, {}, res, PlayerAction(summary="x"))
    found = [p for p in problems if "no character has that id" in p]
    assert len(found) == 1
    assert (
        "'colonel_smirnov'" in found[0] and "'finch_2'" in found[0] and "archivist" not in found[0]
    )
    assert "player, lucy, maine, kiwi" in found[0]
    game.turn = 1
    assert commit(game, {}, res).unknown_ids == ["colonel_smirnov"]  # left out, and said


def test_a_newcomer_named_in_the_same_answer_is_no_unknown_id(game):
    res = Adjudication(
        new_people=[NewPerson(name="Walter Boyle")],
        accepted_events=[
            AcceptedEvent(description="x", actor_ids=["walter_boyle"], witness_ids=["Walter Boyle"])
        ],
        scene_update=SceneUpdate(add_present_ids=["walter_boyle"]),
    )
    assert unknown_id_problems(game, res) == []


def test_the_director_is_refused_an_unknown_id_and_its_drop_is_said(game):
    d = DirectorTurn(enter_character_ids=["colonel_smirnov"], urgent_character_ids=["lucy"])
    assert any("'colonel_smirnov'" in p for p in director_problems(game, d))
    assert any("colonel_smirnov" in note for note in fix_director(game, d))


# --- the prompts (TASK-035.6) ----------------------------------------------------------------------------------------


def test_the_planner_sees_the_place_ids_and_a_viewer_only_names(game):
    _go(game, location="Kael's flat")
    assert "Location: Kael's flat [p2]" in P.public_scene(game)
    assert "Location: Kael's flat\n" in P.public_scene(game, "player")
    assert "[p" not in P.public_scene(game, "lucy")
    assert P.places_list(game) == "- [p2] Kael's flat (here)\n- [p1] Bar"


def test_the_list_is_bounded_and_keeps_the_scene_and_what_the_turn_names(game):
    for i in range(20):
        _go(game, location=f"room {i}")
    _go(game, place_id="p5")
    listed = [e.id for e in E.listed_places(game, "I head back to the Bar")]
    assert len(listed) == E.LISTED_PLACES and listed[:2] == ["p5", "p1"]


# --- items (TASK-035.8) ----------------------------------------------------------------------------------------------


def test_carried_items_are_registered_and_an_id_is_never_given_twice(game):
    _go(game, player_gains=[CarriedItem(name="a brass key")])  # i1 is the shard in the scene
    assert _get(game, "i2").kind == EntityKind.ITEM
    _go(game, player_loses=["i2"])
    _go(game, player_gains=[CarriedItem(name="a silver key")])
    assert [i.id for i in game.inventory] == ["i3"] and E.name(game, "i2") == "a brass key"


# --- seeding and old saves (TASK-035.7, TASK-035.5) ------------------------------------------------------------------


def test_the_card_seeds_the_registry(base_state: SessionState):
    base_state.analysis = CardAnalysis(
        places=[NamedEntity(name="Afterlife", description="a mercs' bar"), NamedEntity(name="bar")],
        things=[NamedEntity(name="the shard")],
        factions=[NamedEntity(name="Arasaka")],
    )
    game = story.new_game(base_state, "first message")
    assert [(e.id, e.name, e.source) for e in game.entities] == [
        ("p1", "Afterlife", EntitySource.CARD),
        ("p2", "bar", EntitySource.CARD),
        ("i1", "the shard", EntitySource.CARD),
        ("f1", "Arasaka", EntitySource.CARD),
    ]
    assert game.scene.place_id == "p2" and game.time_places == [
        "p2"
    ]  # the opening's "Bar" is the card's bar


def test_an_old_save_gets_a_place_for_each_location_string(game):
    data = json.loads(game.model_dump_json())
    data.pop("entities")
    data["scene"].pop("place_id")
    data["scene"]["location"] = "The kitchen at Larkmoor House — the range fire banked high"
    data["time_places"] = ["The hall, Larkmoor House", data["scene"]["location"]]
    data["climax_location"] = "The hall, Larkmoor House"
    data["ledger"][0]["location"] = "The hall, Larkmoor House"
    data["inventory"] = [{"id": "i1", "name": "a lamp"}]
    old = load_game(data)
    assert [(e.id, e.name) for e in old.entities] == [
        ("p1", "The hall, Larkmoor House"),
        (
            "p2",
            "The kitchen at Larkmoor House — the range fire banked high",
        ),  # whole: no split at the dash
        ("i1", "a lamp"),
        ("i2", "a shard"),  # the scene's object, a thing of its place (TASK-037)
    ]
    assert (old.scene.place_id, old.time_places, old.climax_location) == ("p2", ["p1", "p2"], "p1")
    assert old.ledger[0].place_id == "p1"
    again = load_game(json.loads(old.model_dump_json()))
    assert again.entities == old.entities  # loading twice changes nothing
