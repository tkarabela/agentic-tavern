"""TASK-037: places with state. A place keeps its things and its links; leaving writes, entering restores; a thing
has one home; links merge; the card's layout is seeded and shown; every view takes a viewer; who was left where."""

import json
from typing import Any

from agentic_tavern.game import entities as E
from agentic_tavern.game import places as PL
from agentic_tavern.game import prompts as P
from agentic_tavern.game import story
from agentic_tavern.game.card_layout import clean_layout, layout_problems
from agentic_tavern.game.enums import EntityKind, LinkState
from agentic_tavern.game.llm_schemas import (
    Adjudication,
    BeatSheet,
    CarriedItem,
    Moment,
    SameAs,
    SceneUpdate,
    WayUpdate,
)
from agentic_tavern.game.migrations import load_game
from agentic_tavern.game.planner_checks import place_problems
from agentic_tavern.game.stages.commit import commit
from agentic_tavern.game.state import Entity, GameState
from agentic_tavern.models import (
    CardAnalysis,
    CardLayout,
    LayoutPlace,
    LayoutRuling,
    LayoutWay,
    SessionState,
)


def _go(game: GameState, **su: Any) -> Any:
    game.turn += 1
    return commit(game, {}, Adjudication(scene_update=SceneUpdate(**su)))


def _p(game: GameState, pid: str | None) -> Entity:
    p = PL.place(game, pid or "")
    assert p is not None
    return p


def _t(game: GameState, tid: str) -> Entity:
    t = E.get(game, tid)
    assert t is not None
    return t


def _ids(game: GameState, pid: str = "") -> list[str]:
    return [t.id for t in PL.things(game, pid or game.scene.place_id)]


# --- leaving writes, entering restores (TASK-037.2) -----------------------------------------------------------------


def test_a_return_restores_what_was_left_in_the_state_it_was_left_in(game):
    bar = game.scene.place_id
    _go(game, objects=["[i1] a shard, cracked", "a planner, open to the Daegu page"])
    assert game.scene.notable_objects == ["a shard, cracked", "a planner, open to the Daegu page"]
    left = _ids(game)
    changes = _go(game, location="the back alley")
    assert game.scene.notable_objects == []  # a new place: nothing yet
    assert "objects cleared (new location)" not in str(changes)
    _go(game, objects=["a dumpster"])
    changes = _go(game, place_id=bar)
    assert game.scene.place_id == bar and _ids(game) == left
    assert game.scene.notable_objects == ["a shard, cracked", "a planner, open to the Daegu page"]
    assert any(
        "back in a place last played at turn 2; objects restored" in line for line in changes.scene
    )
    assert "Back here: last played at turn 2" in P.public_scene(game)
    # the alley kept its own
    assert [t.name for t in PL.things(game, "p2")] == ["a dumpster"]


def test_the_list_written_on_the_turn_of_a_return_only_adds(game):
    bar = game.scene.place_id
    _go(game, location="the back alley")
    _go(
        game, place_id=bar, objects=["a fresh glass on the bar"]
    )  # written before the shard was shown
    assert game.scene.notable_objects == ["a shard", "a fresh glass on the bar"]


def test_a_redescribed_place_keeps_its_things_by_their_ids(game):
    _go(game, objects=["[i1] the shard, now in two pieces", "a bottle"])
    assert _ids(game) == ["i1", "i2"]
    _go(game, objects=["[i2] the bottle, empty"])  # the shard left out: gone, with the reason
    assert _ids(game) == ["i2"] and game.scene.notable_objects == ["the bottle, empty"]
    assert "left out" in _t(game, "i1").gone
    # no id, but the exact name of a thing here: that thing
    _go(game, objects=["The bottle, empty", "a coaster"])
    assert _ids(game) == ["i2", "i3"]


def test_a_place_keeps_at_most_its_cap_dropping_the_least_recent(game):
    _go(game, objects=[f"thing {n}" for n in range(PL.PLACE_THINGS + 2)])
    assert len(_ids(game)) == PL.PLACE_THINGS


# --- one home (TASK-037.3) ------------------------------------------------------------------------------------------


def test_what_the_player_takes_leaves_the_place_and_what_they_put_down_stays_there(game):
    bar = game.scene.place_id
    _go(game, player_gains=[CarriedItem(id="i1", name="the shard")])
    assert [i.id for i in game.inventory] == ["i1"] and _ids(game) == []
    _go(game, location="the back alley")
    _go(game, player_loses=["i1"], objects=["[i1] the shard, set on a crate"])
    assert game.inventory == [] and _ids(game) == ["i1"] and PL.where(game, "i1") == "p2"
    _go(game, place_id=bar)
    assert _ids(game) == [] and PL.where(game, "i1") == "p2"  # still where it was put down
    # what the player parts with and puts nowhere is gone
    _go(game, player_gains=[CarriedItem(name="a coin")])
    _go(game, player_loses=["a coin"])
    assert PL.where(game, "i2") == PL.GONE and "parted with" in _t(game, "i2").gone


def test_a_thing_listed_in_a_second_place_is_refused_and_the_retry_told_where_it_is(game):
    _go(game, location="the back alley")
    res = Adjudication(scene_update=SceneUpdate(objects=["[i1] the shard"]))
    problems = place_problems(game, res)
    assert any("which is in Bar [p1]: a thing is in one place" in p for p in problems)
    # still listed after the retry: moved, and said
    game.turn += 1
    changes = commit(game, {}, res)
    assert PL.where(game, "i1") == "p2" and any(
        "moved here from Bar [p1]" in n for n in changes.places
    )


def test_a_carried_thing_listed_here_is_refused_unless_put_down(game):
    _go(game, player_gains=[CarriedItem(name="a lamp")])
    lamp = game.inventory[0].id
    listed = SceneUpdate(objects=[f"[{lamp}] a lamp on the table"])
    assert any(
        "which the player carries" in p
        for p in place_problems(game, Adjudication(scene_update=listed))
    )
    put = SceneUpdate(objects=[f"[{lamp}] a lamp on the table"], player_loses=[lamp])
    assert place_problems(game, Adjudication(scene_update=put)) == []
    invented = SceneUpdate(objects=["[i99] a ghost"])  # an id nothing has: a new thing, no retry
    assert place_problems(game, Adjudication(scene_update=invented)) == []
    game.turn += 1
    commit(game, {}, Adjudication(scene_update=invented))
    assert [t.name for t in PL.things(game, game.scene.place_id)] == ["a ghost"]


# --- links (TASK-037.5) ---------------------------------------------------------------------------------------------


def test_a_new_place_is_linked_from_the_last_and_links_merge(game):
    bar = game.scene.place_id
    _go(game, location="the back alley")
    alley = game.scene.place_id
    assert [lk.to for lk in _p(game, bar).links] == [alley]
    assert [lk.to for lk in _p(game, alley).links] == [bar]
    _go(game, ways=[WayUpdate(to=bar, state=LinkState.BLOCKED, how="the back door")])
    lk = _p(game, alley).links[0]
    assert (lk.state, lk.how) == (LinkState.BLOCKED, "the back door")
    _go(
        game, ways=[WayUpdate(to=bar, how="")]
    )  # a way named again without a state keeps the one it has
    assert _p(game, bar).links[0].state == LinkState.OPEN  # open is a state: given here by default
    _go(game, location="the roof")
    _go(game, place_id=bar)  # a known place along no known link: allowed, linked and said
    assert any(lk.to == bar for lk in _p(game, "p3").links)


def test_a_place_inside_another_names_its_parent_and_needs_no_link(game):
    bar = game.scene.place_id
    changes = _go(game, location="the back room", inside=bar)
    room = game.scene.place_id
    assert _p(game, room).parent_id == bar and _p(game, room).links == []
    assert game.scene.location == "the back room (Bar)"  # the header: its name and its parent's
    assert any("is in Bar [p1]" in n for n in changes.places)
    assert "- [p2] the back room, in Bar [p1] (here)" in P.places_list(game)
    assert PL.set_parent(game, bar, room) == ""  # no loop


def test_ways_and_parents_must_be_listed_places(game):
    res = Adjudication(
        scene_update=SceneUpdate(location="x", inside="p77", ways=[WayUpdate(to="p88")])
    )
    problems = place_problems(game, res)
    assert any("inside is 'p77'" in p for p in problems) and any(
        "ways[0].to is 'p88'" in p for p in problems
    )


# --- views (TASK-037.6) ---------------------------------------------------------------------------------------------


def test_every_view_takes_a_viewer(game):
    bar = game.scene.place_id
    _go(game, location="the back alley")
    _go(game, ways=[WayUpdate(to=bar, state=LinkState.HIDDEN, how="a crawlspace")])
    _go(game, objects=["a dumpster"])
    _p(game, game.scene.place_id).note = "the dealer's stash is behind the dumpster"
    planner, actor, writer = (
        P.public_scene(game),
        P.public_scene(game, "lucy"),
        P.public_scene(game, "player"),
    )
    assert "Location: the back alley [p2]\n" in planner
    assert "Leads to: Bar [p1] by a crawlspace (hidden)" in planner
    assert "Note (private): the dealer's stash" in planner
    assert "Notable things here: [i2] a dumpster" in planner
    for view in (actor, writer):
        assert (
            "Location: the back alley\n" in view
            and "crawlspace" not in view
            and "stash" not in view
            and "Leads to" not in view
        )
        assert "Notable things here: a dumpster" in view and "[i" not in view


# --- who was left where (TASK-037.7) --------------------------------------------------------------------------------


def test_one_left_behind_is_seen_where_they_were_left_and_comes_back_by_an_entrance(game):
    bar = game.scene.place_id
    _go(game, location="the back alley", remove_present_ids=["maine"])
    assert game.last_seen["maine"] == bar and game.last_seen["lucy"] == "p2"
    assert "Elsewhere, where last seen: Maine (maine): Bar" in P.public_scene(game)
    bring = Adjudication(scene_update=SceneUpdate(add_present_ids=["maine"]))
    assert any("last seen in Bar: give them an entrance" in p for p in place_problems(game, bring))
    entrance = Adjudication(
        scene_update=SceneUpdate(add_present_ids=["maine"]),
        beat_sheet=BeatSheet(moments=[Moment(who="maine", does="Maine shoulders in from the bar")]),
    )
    assert place_problems(game, entrance) == []
    _go(game, place_id=bar)  # back where Maine was left: shown to the planners, no entrance needed
    assert "Last seen here, not in the scene now: Maine (maine)" in P.public_scene(game)
    assert place_problems(game, bring) == []
    # one who walks out while the scene stays is gone to somewhere unknown
    _go(game, remove_present_ids=["lucy"])
    assert "lucy" not in game.last_seen


# --- the card's layout (TASK-037.4) ---------------------------------------------------------------------------------

ORISON = """The Orison is a colony ship.
- Deck 1: Bridge and MARGUERITE's core room.
- Deck 2: Galley, mess hall and crew quarters.
- Deck 7: Cryosleep, sealed.
All 212 are still asleep on the locked Deck 7."""


def _layout() -> CardLayout:
    return CardLayout(
        places=[
            LayoutPlace(name="The Orison"),
            LayoutPlace(
                name="Deck 1", inside="The Orison", contents="Bridge and MARGUERITE's core room."
            ),
            LayoutPlace(
                name="Deck 2",
                inside="The Orison",
                contents="Galley, mess hall and crew quarters.",
                ways=[LayoutWay(to="Deck 1", how="the spine ladder")],
            ),
            LayoutPlace(
                name="Deck 7",
                inside="The Orison",
                contents="Cryosleep, sealed.",
                note="All 212 are still asleep on the locked Deck 7.",
            ),
        ],
        opening_in="Deck 2",
    )


def test_the_layout_is_kept_word_for_word_and_nothing_invented():
    assert layout_problems(_layout(), ORISON) == []
    bad = _layout()
    bad.places[1].contents = "The bridge, where the AI lives"
    bad.places.append(LayoutPlace(name="Deck 9", ways=[LayoutWay(to="Deck 12")]))
    assert (
        len(layout_problems(bad, ORISON)) == 3
    )  # the reworded contents; Deck 9 is not in the card, nor Deck 12
    cleaned = clean_layout(bad, ORISON)
    assert [p.name for p in cleaned.places] == ["The Orison", "Deck 1", "Deck 2", "Deck 7"]
    assert cleaned.places[1].contents == ""
    assert clean_layout(CardLayout(places=[LayoutPlace(name="The Orison")]), ORISON) == CardLayout()


def test_the_layout_is_seeded_and_shown_to_the_planners_on_every_turn(base_state: SessionState):
    base_state.analysis = CardAnalysis(layout=_layout())
    assert base_state.scene is not None
    base_state.scene.location = "the galley"
    game = story.new_game(base_state, "first message")
    deck2 = E.find(game, EntityKind.PLACE, "Deck 2")
    assert _p(game, deck2).parent_id == E.find(game, EntityKind.PLACE, "The Orison")
    assert _p(game, game.scene.place_id).parent_id == deck2  # the opening is on Deck 2
    assert game.scene.location == "the galley (Deck 2)"
    deck1 = E.find(game, EntityKind.PLACE, "Deck 1")
    assert [(lk.to, lk.how) for lk in _p(game, deck2).links] == [(deck1, "the spine ladder")]
    shared = P.shared_context(game)
    assert (
        f"- [{deck2}] Deck 2, in The Orison: Galley, mess hall and crew quarters. Ways: Deck 1 by the spine ladder."
        in shared
    )
    assert "(Private: All 212 are still asleep" in shared
    _go(game, location="the mess hall", inside=deck2)
    assert P.shared_context(game) == shared  # the same prefix on every call


def test_rulings_settle_what_the_card_leaves_open_and_are_shown_as_rulings(
    base_state: SessionState,
):
    lay = _layout()
    lay.rulings = [
        LayoutRuling(
            ruling="Deck 1 is the top deck, Deck 7 the bottom.", places=["Deck 1", "Deck 7"]
        ),
        LayoutRuling(ruling="The engine room is aft.", places=["Engine Room"]),
    ]
    assert layout_problems(lay, ORISON) == [
        "the ruling 'The engine room is aft.' names no listed place in places: name the places it is about"
    ]
    cleaned = clean_layout(lay, ORISON)
    assert [r.ruling for r in cleaned.rulings] == ["Deck 1 is the top deck, Deck 7 the bottom."]
    no_places = CardLayout(rulings=[LayoutRuling(ruling="x", places=["Deck 1"])])
    assert clean_layout(no_places, ORISON) == CardLayout()
    plain = base_state.model_copy(deep=True)
    base_state.analysis = CardAnalysis(layout=cleaned)
    shared = P.shared_context(story.new_game(base_state, "first message"))
    assert "Settled once for this card where it leaves the layout open" in shared
    assert "- Deck 1 is the top deck, Deck 7 the bottom." in shared
    plain.analysis = CardAnalysis(layout=_layout())
    assert "Settled once" not in P.shared_context(story.new_game(plain, "first message"))


def test_a_card_without_a_layout_seeds_none(game):
    assert all(e.parent_id == "" and e.links == [] for e in E.of_kind(game, EntityKind.PLACE))
    assert "Places as the card lays them out" not in P.shared_context(game)


# --- saves, undo and forks ------------------------------------------------------------------------------------------


def test_an_old_save_gets_its_scenes_objects_as_things_and_round_trips(game):
    data = json.loads(game.model_dump_json())
    for e in data["entities"]:
        e.pop("thing_ids", None)
    data["entities"] = [e for e in data["entities"] if e["kind"] != "item"]
    data["scene"]["notable_objects"] = ["a shard", "a lamp"]
    old = load_game(data)
    assert [t.name for t in PL.things(old, old.scene.place_id)] == ["a shard", "a lamp"]
    again = load_game(json.loads(old.model_dump_json()))
    assert again.entities == old.entities and again.last_seen == old.last_seen


def test_a_snapshot_taken_before_a_turn_takes_its_place_changes_back(game):
    before = game.model_dump_json()
    _go(
        game,
        objects=["[i1] the shard, cracked"],
        location="the alley",
        remove_present_ids=["maine"],
    )
    restored = GameState.model_validate_json(before)
    assert restored.entities == GameState.model_validate_json(before).entities
    assert restored.last_seen == {} and _ids(restored, "p1") == ["i1"]
    assert _t(restored, "i1").name == "a shard"


def test_a_place_declared_the_same_as_another_brings_its_things_and_ways(game):
    bar = game.scene.place_id
    _go(game, location="the back alley", remove_present_ids=["maine"])
    _go(game, objects=["a dumpster"])
    _go(game, location="the bar again")  # the model named the bar anew
    _go(game, objects=["a fresh glass"])
    again = game.scene.place_id
    game.turn += 1
    commit(game, {}, Adjudication(same_as=[SameAs(id=again, same_as=bar)]))
    assert (
        game.scene.place_id == bar and E.get(game, again) is not None
    )  # resolves through the merge
    assert [t.name for t in PL.things(game, bar)] == ["a shard", "a fresh glass"]
    assert game.scene.notable_objects == ["a shard", "a fresh glass"]
    alley = _p(game, "p2")
    assert [lk.to for lk in alley.links] == [bar] and [lk.to for lk in _p(game, bar).links] == [
        "p2"
    ]
    assert game.last_seen["maine"] == bar


def test_a_thing_of_the_place_left_listed_on_a_move_stays_there_with_no_retry(game):
    bar = game.scene.place_id
    res = Adjudication(
        scene_update=SceneUpdate(
            location="the back alley", objects=["[i1] the shard", "a dumpster"]
        )
    )
    assert place_problems(game, res) == []
    game.turn += 1
    changes = commit(game, {}, res)
    assert PL.where(game, "i1") == bar and [t.name for t in PL.things(game, "p2")] == ["a dumpster"]
    assert any("left where it is: a shard [i1]" in n for n in changes.places)
