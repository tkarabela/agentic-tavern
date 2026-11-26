"""TASK-043 (no LLM): a chapter opens in a place it knows by id, and the opening in the card's own place (TASK-043.1);
no id is stored in a name (TASK-043.2); a chapter turns the day only on words that name one (TASK-043.3); the label
keeps the opening's words only while they hold, and a countdown in them changes only its number (TASK-043.4)."""

from typing import TYPE_CHECKING, Any

import pytest

from agentic_tavern.game import entities as E
from agentic_tavern.game import places as PL
from agentic_tavern.game import prompts as P
from agentic_tavern.game import scene_clock as SC
from agentic_tavern.game import story
from agentic_tavern.game import time_labels as T
from agentic_tavern.game.enums import EntityKind
from agentic_tavern.game.llm_schemas import Adjudication, ChapterPlan, PlayerAction, SceneUpdate
from agentic_tavern.game.stages.commit import commit
from agentic_tavern.models import (
    CardAnalysis,
    CardLayout,
    LayoutPlace,
    NamedEntity,
    SeedEvent,
    SessionState,
)

if TYPE_CHECKING:
    from agentic_tavern.game.state import Entity, GameState


def _go(game: GameState, **su: Any) -> None:
    game.turn += 1
    commit(game, {}, Adjudication(scene_update=SceneUpdate(**su)), PlayerAction(summary="talks"))


def _get(game: GameState, eid: str) -> Entity:
    e = E.get(game, eid)
    assert e is not None
    return e


def _places(game: GameState) -> list[str]:
    return [e.id for e in E.of_kind(game, EntityKind.PLACE)]


def _chapter(game: GameState, location: str, place_id: str = "", time_skip: str = "none") -> None:
    plan = ChapterPlan(title="t", time_skip=time_skip)
    plan.scene.location, plan.scene.place_id = location, place_id
    story.apply_chapter(game, plan)


# --- TASK-043.1: a chapter's place by id ----------------------------------------------------------------------------


def test_a_chapter_that_goes_on_where_it_is_keeps_the_place_s_id(game: GameState):
    _go(game, location="the parlour")
    here = game.scene.place_id
    known = _places(game)
    # The Quiet House T14: the planner gave the place's id and a long description as its location
    _chapter(
        game,
        "The parlour — windows still streaked from the night's rain, the fire coaxed back",
        place_id=here,
    )
    assert game.scene.place_id == here and _places(game) == known
    assert game.scene.location == "the parlour"  # the place's name, never the description


def test_a_chapter_returns_to_a_listed_place_by_its_id(game: GameState):
    _go(game, location="the parlour")
    parlour = game.scene.place_id
    _go(game, location="the yard")
    _chapter(game, "back in the parlour", place_id=parlour)
    assert game.scene.place_id == parlour


def test_a_chapter_id_that_names_no_place_falls_back_to_the_location(game: GameState):
    known = _places(game)
    # SOLSTICE T23: a character-like id for a place; the location is a new place, as before
    _chapter(game, "The dorm above the fried-chicken restaurant", place_id="haneul_star_dorm")
    assert game.scene.place_id not in known
    assert _get(game, game.scene.place_id).name == "The dorm above the fried-chicken restaurant"


def test_the_chapter_planner_is_shown_the_places_and_asked_for_an_id(game: GameState):
    _go(game, location="the parlour")
    text = P.chapter_user(game)
    assert f"PLACES (ids for scene.place_id):\n- [{game.scene.place_id}] the parlour (here)" in text
    assert "scene.place_id if PLACES lists it" in P.ARC_PLANNER_SYSTEM
    schema = ChapterPlan.model_json_schema()
    scene = schema["$defs"]["ChapterScene"]["properties"]
    assert "also when the chapter goes on" in scene["place_id"]["description"]


def _quiet_house(base_state: SessionState) -> SessionState:
    base_state.analysis = CardAnalysis(
        places=[
            NamedEntity(name="Larkmoor House"),
            NamedEntity(name="Yorkshire"),
            NamedEntity(name="the parlour"),
        ]
    )
    assert base_state.scene is not None
    base_state.scene.location = "The parlour at Larkmoor House \N{EM DASH} tall rain-lashed windows, dust sheets over the good chairs"
    base_state.events = [
        SeedEvent(id="e1", description="a sitting", where="The parlour, Larkmoor House"),
        SeedEvent(id="e2", description="the move", where="Larkmoor House, Yorkshire"),
    ]
    return base_state


def test_the_opening_is_in_the_card_s_own_place(base_state: SessionState):
    game = story.new_game(_quiet_house(base_state), "first message")
    house = E.find(game, EntityKind.PLACE, "Larkmoor House")
    parlour = E.find(game, EntityKind.PLACE, "the parlour") or ""
    assert parlour and game.scene.place_id == parlour  # not a third parlour beside the card's
    assert _get(game, parlour).parent_id == house  # the card's own words put it there
    assert game.scene.location == "the parlour (Larkmoor House)"
    assert base_state.scene is not None
    assert E.key(base_state.scene.location) in {E.key(a) for a in _get(game, parlour).aliases}
    assert game.ledger[0].place_id == parlour  # the backstory's 'The parlour, Larkmoor House'
    assert game.ledger[1].place_id == house  # 'Larkmoor House, Yorkshire': the house, in Yorkshire
    # the string was registered and merged at once: the ids after it are numbered as before (a replay's ids hold)
    assert set(game.entity_merges.values()) == {parlour, house}


def _orison() -> CardLayout:
    return CardLayout(
        places=[
            LayoutPlace(name="the Orison"),
            LayoutPlace(name="Deck 2", inside="the Orison"),
            LayoutPlace(name="Galley", inside="Deck 2"),
            LayoutPlace(name="Docking ring", inside="the Orison"),
            LayoutPlace(name="Airlock C", inside="Docking ring"),
        ],
        opening_in="Airlock C",
    )


@pytest.mark.parametrize(
    "card_places",
    [
        ["the Orison", "Tamsin system"],
        # The Orison as played (EXP-086): the card names the ring and the airlock, so they are seeded before the
        # layout gives their parents, and the opening's three parts are no chain yet
        ["the Orison", "Tamsin system", "Docking ring", "Airlock C"],
    ],
)
def test_the_opening_in_a_laid_out_place_is_that_place(
    base_state: SessionState, card_places: list[str]
):
    base_state.analysis = CardAnalysis(
        places=[NamedEntity(name=n) for n in card_places], layout=_orison()
    )
    assert base_state.scene is not None
    base_state.scene.location = (
        "Docking ring, Airlock C, the Orison \N{EM DASH} outer belt of the Tamsin system"
    )
    game = story.new_game(base_state, "first message")
    assert game.scene.place_id == E.find(game, EntityKind.PLACE, "Airlock C")
    assert game.scene.location == "Airlock C (Docking ring)"


def test_a_place_string_is_never_joined_to_a_place_it_does_not_name(base_state: SessionState):
    base_state.analysis = CardAnalysis(
        places=[NamedEntity(name="the Magpie"), NamedEntity(name="the parlour")],
        layout=CardLayout(
            places=[
                *_orison().places,
                LayoutPlace(name="Bridge", inside="the Orison"),
            ]
        ),
    )
    game = story.new_game(base_state, "first message")
    game.turn = 1
    galley, orison = (E.find(game, EntityKind.PLACE, n) for n in ("Galley", "the Orison"))
    assert E.register(game, EntityKind.PLACE, "Galley, Deck 2") == galley  # one place in the other
    for text in (
        "the Orison \N{EM DASH} Deck 2, mess deck",  # a place inside the Orison: never the Orison (EXP-068.F1)
        "the Orison \N{EM DASH} the mess deck",  # the Orison has parts: what follows the dash may be one
        "the bridge of the Magpie",  # the Orison's bridge is in the Orison
        "Galley, Docking ring",  # not where the galley is
        "the parlour at the vicarage",  # after turn 0 only a place inside another is read so
    ):
        pid = E.register(game, EntityKind.PLACE, text)
        assert pid not in {galley, orison} and _get(game, pid or "").name == text, text


# --- TASK-043.2: no ids in names ------------------------------------------------------------------------------------


def test_an_id_in_a_name_is_never_stored(game: GameState):
    _go(game, location="Docking ring")
    ring = game.scene.place_id
    # The Orison T83: the planner wrote the label it was shown
    assert E.register(game, EntityKind.PLACE, f"Docking ring [{ring}], at Airlock C") == ring
    assert E.register(game, EntityKind.PLACE, f"[{ring}]") == ring
    assert E.register(game, EntityKind.PLACE, "[p99]") is None  # an id that is nothing, and no name
    new = E.add(game, EntityKind.PLACE, f"the hatch (p99) by the ring {ring}")
    assert new.name == "the hatch by the ring"
    assert not [e for e in game.entities if "[" in e.name or "(p" in e.name]


def test_a_list_line_of_several_things_is_one_thing_each(game: GameState):
    # Leo T0: one line held the whole office, each thing after the first with an id of its own
    line = (
        "The unopened bottle of whisky on the filing cabinet; [i19] The coffee cup of rye, half full; "
        "[i20] The desk lamp, on"
    )
    assert PL.split_lines([line]) == [
        "The unopened bottle of whisky on the filing cabinet",
        "[i19] The coffee cup of rye, half full",
        "[i20] The desk lamp, on",
    ]
    _go(game, location="the office", objects=[line])
    names = [t.name for t in PL.things(game, game.scene.place_id)]
    assert names == [
        "The unopened bottle of whisky on the filing cabinet",
        "The coffee cup of rye, half full",
        "The desk lamp, on",
    ]


def test_a_thing_written_with_its_label_keeps_its_id(game: GameState):
    _go(game, location="the office", objects=["the planner, open"])
    (tid,) = [t.id for t in PL.things(game, game.scene.place_id)]
    assert PL.split_id(f"the planner [{tid}], closed") == (tid, "the planner, closed")
    _go(game, objects=[f"the planner [{tid}], closed", "[i99]"])
    assert [(t.id, t.name) for t in PL.things(game, game.scene.place_id)] == [
        (tid, "the planner, closed")
    ]


# --- TASK-043.3: a chapter's day -------------------------------------------------------------------------------------


SOLSTICE_T23 = (
    "About two and a half hours \N{EM DASH} a call-van back to Busan with all five in the back, Bae's sedan "
    "following with its headlights dipped, nobody saying much."
)


def test_a_chapter_turns_the_day_only_on_words_that_name_one(game: GameState):
    game.scene.time = "18:16"
    SC.start(game)
    c = SC.of(game)
    plan = ChapterPlan(title="t", time_skip=SOLSTICE_T23)
    plan.scene.time = "Day 1, around 21:40"
    story.apply_chapter(game, plan)
    assert (SC.day(c), SC.now(c) - c.start) == (
        0,
        204,
    )  # the same evening, not the next day's 21:40
    for skip in ("They meet again the following morning", "overnight", "the next day"):
        game.scene.time = "18:16"
        SC.start(game)
        plan = ChapterPlan(title="t", time_skip=skip)
        plan.scene.time = "21:40"
        story.apply_chapter(game, plan)
        assert SC.day(SC.of(game)) == 1, skip


def test_a_duration_of_hours_and_a_half():
    assert T.duration(SOLSTICE_T23) == 150
    assert T.duration("two hours") == 120


# --- TASK-043.4: the label ------------------------------------------------------------------------------------------


def test_a_countdown_changes_only_its_number(game: GameState):
    game.scene.time = (
        "Late afternoon, thirty-eight minutes before SOLSTICE's Daegu fan-sign is due to start"
    )
    SC.start(game)
    game.turn += 1
    commit(
        game,
        {},
        Adjudication(scene_update=SceneUpdate(elapsed="minutes")),
        PlayerAction(summary="talks"),
    )
    assert (
        game.scene.time
        == "Late afternoon, thirty-four minutes before SOLSTICE's Daegu fan-sign is due to start"
    )


def test_a_label_with_no_time_keeps_the_opening_s_words_only_in_the_opening_scene(game: GameState):
    game.scene.time = "Immediately after boarding; Abara's ten-minute clock has just started"
    SC.start(game)
    _go(game, elapsed="a_while")
    assert game.scene.time.startswith("Immediately after boarding")  # the opening scene goes on
    _go(game, location="the galley", elapsed="an_hour")
    SC.new_scene(game)
    _go(game, elapsed="minutes")
    assert (
        game.scene.time == f"{T.span_words(84).capitalize()} in"
    )  # 20 + 60 + 4 minutes since the opening
