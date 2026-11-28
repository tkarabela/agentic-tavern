"""TASK-053: a return finds the place's own list. The places a planner is shown put the ones the scene was in before
the card's unvisited ones (053.2); the cap drops the thing least in play, not the list's first line (053.3); on a move,
what someone going along took goes with the scene, and a return does not put it back (053.4)."""

from typing import TYPE_CHECKING, Any

from agentic_tavern.game import entities as E
from agentic_tavern.game import places as PL
from agentic_tavern.game.enums import EntityKind, EntitySource
from agentic_tavern.game.llm_schemas import AcceptedEvent, Adjudication, SceneUpdate
from agentic_tavern.game.stages.commit import commit

if TYPE_CHECKING:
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


def _names(game: GameState, pid: str = "") -> list[str]:
    return [t.name for t in PL.things(game, pid or game.scene.place_id)]


# --- the places a planner is shown (TASK-053.2) ---------------------------------------------------------------------


def test_a_place_the_scene_was_in_is_listed_before_the_card_places_it_never_was(game):
    # EXP-088's Orison: the opening's corridor, then thirty places of the card's layout seeded at turn 0
    corridor = game.scene.place_id
    for n in range(E.LISTED_PLACES + 5):
        E.add(game, EntityKind.PLACE, f"Deck {n}", source=EntitySource.CARD)
    _go(game, location="the galley")
    for _ in range(10):
        _go(game)  # the scene stays in the galley: the corridor was last named at turn 0
    listed = [e.id for e in E.listed_places(game)]
    assert listed[0] == game.scene.place_id and corridor in listed[:2]


def test_a_place_played_in_for_a_while_is_as_recent_as_its_last_turn_there(game):
    bar = game.scene.place_id
    _go(game, location="the back alley")
    alley = game.scene.place_id
    _go(game, place_id=bar)
    for _ in range(5):
        _go(game)
    _go(game, location="the roof")
    other = E.add(game, EntityKind.PLACE, "the docks")  # named at this turn, never visited
    E.touch(game, other.id)
    listed = [e.id for e in E.listed_places(game)]
    assert listed.index(bar) < listed.index(
        alley
    )  # played in until the turn before; the alley only at turn 1


# --- the cap keeps what is in play (TASK-053.3) ----------------------------------------------------------------------


def test_a_complete_list_over_the_cap_drops_its_last_line_not_its_first(game):
    _go(game, objects=[f"a thing number {n}" for n in range(PL.PLACE_THINGS)])
    kept = [f"[{t.id}] {t.name}" for t in PL.things(game, game.scene.place_id)]
    # EXP-088's Thistle T32: every thing listed again with its id, and one new line, the thirteenth
    changes = _go(game, objects=[*kept, "a jug of thin beer"])
    assert len(_names(game)) == PL.PLACE_THINGS
    assert "a thing number 0" in _names(game)  # the first line is kept
    assert "not kept (over 12): a jug of thin beer" in changes.places


def test_the_cap_keeps_a_thing_the_turn_s_events_name(game):
    _go(game, objects=["Mira's map case, strapped, against the chair"])
    _go(
        game,
        objects=[
            "[i2] Mira's map case, strapped, against the chair",
            *[f"a mug {n}" for n in range(11)],
        ],
    )
    lines = [f"[{t.id}] {t.name}" for t in PL.things(game, game.scene.place_id)]
    _go(
        game,
        ("Lucy sets a second jug of beer on the table and nods at the map case.", ["lucy"]),
        objects=[*lines[1:], "a second jug of beer", lines[0]],
    )
    names = _names(game)
    assert any("map case" in n for n in names) and any("jug" in n for n in names)
    dropped = [t for t in E.of_kind(game, EntityKind.ITEM) if t.gone.startswith("not kept")]
    assert [t.name for t in dropped] == [
        "a mug 10"
    ]  # named in no event, and listed last of the unnamed


def test_a_thing_named_long_ago_goes_before_one_named_lately(game):
    _go(game, ("Maine taps the brass clock.", ["maine"]), objects=["a brass clock"])
    for _ in range(PL.PLAY_TURNS):
        _go(game)
    _go(
        game,
        ("Maine kicks the bucket over.", ["maine"]),
        objects=["[i2] a brass clock", "a bucket"],
    )
    lines = [f"[{t.id}] {t.name}" for t in PL.things(game, game.scene.place_id)]
    for _ in range(PL.PLAY_TURNS):
        _go(game)
    _go(
        game,
        ("Lucy stacks every cup on the bar.", ["lucy"]),  # the cups are in play
        objects=[*lines, *[f"a cup with {n} chips in it" for n in range(PL.PLACE_THINGS - 1)]],
    )
    assert "a brass clock" not in _names(game) and "a bucket" in _names(game)


# --- what goes along on a move (TASK-053.4) --------------------------------------------------------------------------


def test_a_thing_someone_going_along_takes_goes_with_the_scene_and_a_return_does_not_put_it_back(
    game,
):
    van = game.scene.place_id
    _go(
        game,
        objects=[
            "the small Bluetooth speaker, face-down on the seat",
            "the navigation screen on the dash",
        ],
    )
    # EXP-088's SOLSTICE T16: the event the turn before the move
    _go(game, ("Lucy takes the speaker by its handle and gets out first.", ["lucy"]))
    changes = _go(game, location="the venue forecourt", objects=["the steel rope barrier"])
    forecourt = game.scene.place_id
    assert _names(game) == [
        "the steel rope barrier",
        "the small Bluetooth speaker, face-down on the seat",
    ]
    assert any(line.startswith("came along from") for line in changes.places)
    _go(game, place_id=van)
    assert _names(game) == ["the navigation screen on the dash"]  # T39: the speaker is not put back
    assert PL.where(game, "i2") == forecourt


def test_a_thing_listed_with_its_id_in_the_new_place_s_list_moves_when_it_was_taken_along(game):
    _go(game, objects=["a saddled grey mare, tied at the ring"])
    _go(game, ("Kael mounts the saddled grey mare.", ["player"]))
    _go(
        game,
        location="the ridge track",
        objects=["[i2] the grey mare, tethered to a stone", "a cairn"],
    )
    assert PL.where(game, "i2") == game.scene.place_id


def test_a_thing_not_taken_or_put_down_again_stays_where_it_was(game):
    yard = game.scene.place_id
    _go(game, objects=["a saddled grey mare", "a mounting block", "a tin cup"])
    _go(
        game,
        ("Maine does not lead the mare out of the yard.", ["maine"]),
        ("Lucy says she will bring the mounting block back.", ["lucy"]),
        ("Lucy picks up the tin cup, drinks, and sets the cup down on the block.", ["lucy"]),
    )
    _go(game, location="the ridge track")
    assert _names(game, yard) == ["a saddled grey mare", "a mounting block", "a tin cup"]


def test_a_thing_taken_by_someone_who_stays_behind_stays(game):
    yard = game.scene.place_id
    _go(game, objects=["a lantern"])
    _go(
        game, ("Kiwi takes the lantern.", ["kiwi"])
    )  # Kiwi is not in the scene, and does not come along
    _go(game, location="the ridge track")
    assert _names(game, yard) == ["a lantern"]


def test_nothing_goes_along_when_the_scene_stays(game):
    _go(game, objects=["a lantern"])
    _go(game, ("Lucy takes the lantern.", ["lucy"]))
    assert _names(game) == ["a lantern"]


def test_only_a_thing_that_is_the_verb_s_object_is_taken(game):
    # the misses of the first rule on EXP-086's and EXP-088's replays
    yard = game.scene.place_id
    _go(
        game,
        objects=[
            "the inner airlock door, standing open",
            "the hatch, its wheel spun free",
            "a stack of venue chairs against the wall",
            "the dry-stone wall running grey along the shoulder",
            "a saddled grey mare",
        ],
    )
    _go(
        game,
        ("The lift doors open before anyone touches them.", ["lucy"]),
        ("Lucy takes the lip of the hatch and tests a rung.", ["lucy"]),
        ("Maine, carrying the stack of fans' letters toward the van.", ["maine"]),
        ("Kael mounts the grey mare with Lucy's help.", ["player"]),
    )
    _go(game, location="the road")
    assert _names(game) == ["a saddled grey mare"]
    assert len(_names(game, yard)) == 4  # the door, the hatch, the chairs and the wall stay
