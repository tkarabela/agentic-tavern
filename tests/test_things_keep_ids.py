"""TASK-044: a thing keeps its id when its line is reworded or it moves (EXP-086.F6, EXP-086.F7)."""

from typing import TYPE_CHECKING, Any

from agentic_tavern.game import entities as E
from agentic_tavern.game import places as PL
from agentic_tavern.game.enums import EntityKind
from agentic_tavern.game.llm_schemas import Adjudication, CarriedItem, SceneUpdate
from agentic_tavern.game.stages.commit import commit
from agentic_tavern.game.world import carry

if TYPE_CHECKING:
    from agentic_tavern.game.state import GameState


def _go(game: GameState, **su: Any) -> Any:
    game.turn += 1
    return commit(game, {}, Adjudication(scene_update=SceneUpdate(**su)))


def _ids(game: GameState, pid: str = "") -> list[str]:
    return [t.id for t in PL.things(game, pid or game.scene.place_id)]


def _items(game: GameState) -> int:
    return len(E.of_kind(game, EntityKind.ITEM))


# --- the head of a line (TASK-044.1) --------------------------------------------------------------------------------


def test_the_head_is_what_the_thing_is_before_what_is_said_about_it():
    assert PL.head("the dead mic pack, battery housing loose") == ["dead", "mic", "pack"]
    assert PL.head("A letter from Leeds, opened, propped against the tea tray") == ["letter"]
    assert PL.head("the stairwell lamps on the fourth landing") == ["stairwell", "lamp"]
    assert PL.head("Cha Mi-ran's copy of Seoul's page") == ["cha", "mi-ran's", "copy"]
    assert PL.head("the window shutter — latched against the night") == ["window", "shutter"]


def test_two_heads_match_only_on_the_same_head_noun_and_never_a_second_of_a_kind():
    assert (
        PL.same_thing("the grey mare, haltered in her stall", "a saddled grey mare, tied off")[0]
        >= 0.5
    )
    assert PL.same_thing("A letter from Leeds", "the tea tray") == (0.0, 0)
    assert PL.same_thing("a second dead mic pack", "a dead mic pack, battery loose") == (0.0, 0)
    # one word against two: alike by half, and a head of one word
    assert PL.same_thing("the front door, chain off", "The door to the back room") == (0.5, 1)


# --- a line with no id is the thing it names, wherever it is (TASK-044.1) ------------------------------------------


def test_a_reworded_thing_here_keeps_its_id(game):
    _go(game, objects=["Jae's dented thermos, lid on", "a paper cup"])
    thermos, cup = _ids(game)
    n = _items(game)
    _go(
        game, objects=[f"[{cup}] a paper cup", "the dented thermos, lid off and steaming"]
    )  # its id dropped
    assert thermos in _ids(game) and _items(game) == n
    assert E.name(game, thermos) == "the dented thermos, lid off and steaming"


def test_a_head_of_one_word_names_only_the_same_head(game):
    _go(game, objects=["the property ledger, chained to the counter"])
    n = _items(game)
    _go(game, objects=["the ledger, open at a page"])  # 'ledger' is not 'property ledger'
    assert _items(game) == n + 1


def test_a_thing_carried_listed_without_its_id_stays_carried_and_is_not_made_again(game):
    carry(game, CarriedItem(name="a salvage helmet with a scuffed visor"))
    helmet = game.inventory[-1].id
    n = _items(game)
    notes = _go(game, objects=["the salvage helmet, visor down"]).places
    assert _items(game) == n and helmet not in _ids(game)
    assert any("kept carried" in x for x in notes)


def test_a_thing_left_out_of_a_list_and_listed_again_keeps_its_id(game):
    _go(game, objects=["the window shutter, latched against the night", "a narrow bed"])
    shutter, bed = _ids(game)
    _go(game, objects=[f"[{bed}] a narrow bed"])  # the shutter left out: gone
    assert PL.where(game, shutter) == PL.GONE
    notes = _go(
        game, objects=[f"[{bed}] a narrow bed", "the window shutter, unlatched and propped open"]
    ).places
    assert shutter in _ids(game) and PL.where(game, shutter) == game.scene.place_id
    assert any("listed again" in x for x in notes)


def test_a_thing_in_another_place_is_matched_by_the_same_head_of_two_words(game):
    bar = game.scene.place_id
    _go(game, objects=["Bae's leather satchel, flap open"])
    satchel = _ids(game)[0]
    _go(game, location="the back office")
    notes = _go(game, objects=["Bae's leather satchel, lying flat on the desk"]).places
    assert _ids(game) == [satchel] and satchel not in _ids(game, bar)
    assert any("moved here from" in x for x in notes)


def test_a_fixture_in_another_place_is_not_taken_by_a_head_of_one_word(game):
    _go(game, objects=["the door, ajar on a cot"])
    _go(game, location="the stair")
    n = _items(game)
    _go(game, objects=["the door, shut"])  # another place's door
    assert _items(game) == n + 1


def test_two_candidates_make_a_new_thing(game):
    _go(game, objects=["a brass oil lamp, lit", "a brass oil lamp, dark"])
    lit, dark = _ids(game)
    n = _items(game)
    _go(
        game,
        objects=[
            f"[{lit}] a brass oil lamp, lit",
            f"[{dark}] a brass oil lamp, dark",
            "the brass oil lamp, smoking",
        ],
    )
    assert _items(game) == n + 1


def test_two_lines_of_one_list_never_take_the_same_thing(game):
    _go(game, objects=["a paper cup, untouched"])
    n = _items(game)
    _go(game, objects=["the paper cup, untouched", "a paper cup, half full"])
    assert _items(game) == n + 1 and len(_ids(game)) == 2


def test_a_thing_the_player_parted_with_is_not_taken_back_from_far(game):
    _go(game, objects=["the brass token stamped Korash"])
    token = _ids(game)[0]
    PL.lose(game, token, "the player parted with it at turn 1")
    _go(game, location="the yard")
    n = _items(game)
    _go(game, objects=["the brass token stamped Korash, in the mud"])
    assert _items(game) == n + 1


# --- an opening's and a chapter's list (TASK-044.3) -----------------------------------------------------------------


def test_add_things_keeps_the_thing_whose_id_a_line_carries_and_brings_it_here(game):
    _go(game, objects=["Gennady's small notebook of poems"])
    notebook = _ids(game)[0]
    _go(game, location="the terrace")
    here = game.scene.place_id
    PL.add_things(game, here, [f"[{notebook}] Gennady's poetry notebook, buttoned in his pocket"])
    assert _ids(game, here) == [notebook]
    assert E.name(game, notebook) == "Gennady's poetry notebook, buttoned in his pocket"


def test_add_things_matches_a_line_without_an_id_and_leaves_a_carried_thing_carried(game):
    carry(game, CarriedItem(name="Master Tull's chart, folded"))
    chart = game.inventory[-1].id
    _go(game, location="the loft")
    here = game.scene.place_id
    n = _items(game)
    PL.add_things(game, here, ["Master Tull's chart, spread flat on the boards", "a loft ladder"])
    assert _items(game) == n + 1  # only the ladder is new
    assert chart not in _ids(game, here) and PL.where(game, chart) == PL.CARRIED


def test_a_list_that_keeps_every_id_or_names_only_new_things_changes_nothing_else(game):
    _go(game, objects=["the grey mare, tethered", "a mounting block"])
    mare, block = _ids(game)
    before = {t.id: t.name for t in E.of_kind(game, EntityKind.ITEM)}
    _go(
        game,
        objects=[
            f"[{mare}] the grey mare, tethered",
            f"[{block}] a mounting block",
            "a coil of rope",
        ],
    )
    after = {t.id: t.name for t in E.of_kind(game, EntityKind.ITEM)}
    assert {k: v for k, v in after.items() if k in before} == before and len(after) == len(
        before
    ) + 1


# --- a thing taken away keeps its id when it comes back reworded (TASK-061, from its step 0's archived pairs) ---------


def test_a_possessive_is_the_same_word_with_or_without_its_s():
    assert PL.same_thing(
        "the Hollow Court's writ, wax broken", "the Hollow Court writ, lying flat"
    ) == (
        1.0,
        3,
    )
    assert PL.owner("Choi Dabin's selfie stick, folded flat") == "dabin"
    assert PL.owner("a pie case with two pies left") == ""


def test_a_thing_left_out_comes_back_with_its_possessive_written_otherwise(game):
    _go(
        game,
        objects=["the Hollow Court's writ, wax broken, lifted in Rook's hand", "a stub of candle"],
    )
    writ, candle = _ids(game)
    _go(game, objects=[f"[{candle}] a stub of candle"])  # the writ left out: gone
    _go(
        game,
        objects=[
            f"[{candle}] a stub of candle",
            "the Hollow Court writ, lying flat on the counter",
        ],
    )
    assert writ in _ids(game) and len(_ids(game)) == 2


def test_a_thing_in_another_place_is_the_one_its_owner_names(game):
    _go(game, objects=["Dabin's selfie stick, clipped and ready"])
    stick = _ids(game)[0]
    _go(game, location="the stage door")
    _go(game, objects=["Choi Dabin's selfie stick, folded flat beside the photocards"])
    assert _ids(game) == [stick]


def test_a_thing_left_out_is_the_one_whose_head_holds_the_other(game):
    _go(game, objects=["Thistle's tiny ledger, open to a sixth inked line", "a clay dish"])
    ledger, dish = _ids(game)
    _go(game, location="the stable loft")
    _go(game, location="the taproom")  # the ledger stays in the first room
    PL.lose(game, ledger, "left out of the place's list at turn 3")
    _go(game, objects=["Thistle's ledger, shut across her knees"])
    assert _ids(game) == [ledger] and dish not in _ids(game)


def test_a_thing_in_another_place_is_not_taken_by_words_alone(game):
    _go(game, objects=["the right-hand branch's deck plates, furred with frost"])
    _go(game, location="the tug's cabin")
    n = _items(game)
    _go(game, objects=["the deck plate at the foot of the fold-down table"])
    assert _items(game) == n + 1


def test_two_owners_or_another_of_a_kind_stay_apart(game):
    _go(game, objects=["Yerim's steel thermos, half full"])
    _go(game, location="the van")
    n = _items(game)
    _go(game, objects=["Jiwoo's steel thermos, empty", "a second steel thermos, lid off"])
    assert _items(game) == n + 2


def test_a_thing_left_out_with_no_owner_is_the_one_whose_head_holds_the_other(game):
    _go(game, objects=["a hard black pen case, open, a pen laid across it", "a stopwatch"])
    case, watch = _ids(game)
    _go(game, objects=[f"[{watch}] a stopwatch"])  # the pen case left out: gone
    _go(game, objects=[f"[{watch}] a stopwatch", "a pen case, open, one pen flat beside it"])
    assert case in _ids(game) and len(_ids(game)) == 2


def test_a_thing_left_out_handed_to_the_player_reworded_keeps_its_id(game):
    _go(game, objects=["Katya's powder compact, lying open between you", "a card shoe"])
    compact, shoe = _ids(game)
    # an older wording kept by a merge, as EXP-088's compact had at T5
    thing = E.get(game, compact)
    assert thing is not None
    thing.aliases.append("Katya's open powder compact")
    _go(game, objects=[f"[{shoe}] a card shoe"])  # the compact left out: gone
    n, would_be = _items(game), E.next_id(game, EntityKind.ITEM)
    _go(
        game,
        objects=[f"[{shoe}] a card shoe"],
        player_gains=[CarriedItem(name="an open powder compact of enamelled silver")],
    )
    assert [i.id for i in game.inventory] == [compact] and _items(game) == n
    # the id the gain would have had is used up, as a list line's join uses it: later ids are numbered as before
    assert E.current_id(game, would_be) == compact


def test_what_the_player_gains_that_names_no_thing_is_new(game):
    _go(game, objects=["a card shoe"])
    n = _items(game)
    _go(game, player_gains=[CarriedItem(name="a folded note in a stranger's hand")])
    assert _items(game) == n + 1 and game.inventory[-1].id not in _ids(game)
