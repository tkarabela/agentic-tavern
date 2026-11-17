"""Older saves load, upgraded to the current shape (game.migrations)."""

import copy

from agentic_tavern.game import writer as W
from agentic_tavern.game.llm_schemas import (
    CarriedItem,
)
from agentic_tavern.game.migrations import load_game, upgrade_game
from tests.fakes import sheet


def test_old_saves_still_load(game):
    data = game.model_dump(exclude={"threads", "version", "turn_summaries", "arc_state", "chapter"})
    data["turn"] = 1
    data["transcript"] = [
        {"id": 0, "seq": 1, "turn": 0, "kind": "dialogue", "speaker_id": "lucy", "text": "Hi."}
    ]
    old = load_game(data)
    assert (
        [t.id for t in old.threads] == ["t1", "t2"]
        and old.arc_state == "active"
        and old.version == "0.1.0"
    )
    history = [
        m["content"] for m in W.writer_messages(old, "x", sheet()) if m["role"] == "assistant"
    ]
    assert history == ['Lucy Kushinada: "Hi."']


def test_old_saves_get_an_arc_clock(game):
    data = game.model_dump()
    data.update(version="0.2.0", last_advance_turn=4, last_arc_turn=0)
    assert load_game(data).last_arc_turn == 4


def test_upgrades_leave_current_saves_alone_and_run_once(game):
    data = game.model_dump() | {"last_advance_turn": 4, "last_arc_turn": 0}
    assert load_game(dict(data)).last_arc_turn == 0  # 0.3.0+ keeps its own arc clock
    old = upgrade_game(data | {"version": "0.2.0"})
    assert old["last_arc_turn"] == 4 and old["version"] == "0.2.0"
    assert upgrade_game(copy.deepcopy(old)) == old


def test_old_saves_with_string_inventory_load(game):
    data = game.model_dump() | {"version": "0.3.0", "inventory": ["a map case"]}
    assert load_game(data).inventory == [CarriedItem(id="i1", name="a map case")]


def test_old_saves_have_no_assumed_items_and_the_first_opening(game):
    raw = game.model_dump()
    raw.pop("greeting")
    raw["version"] = "0.3.2"  # before alternate openings and carried item ids
    raw["inventory"] = [{"name": "a map case", "concealed": False}]
    old = load_game(raw)
    assert old.greeting == 0 and old.inventory == [CarriedItem(id="i1", name="a map case")]


def test_old_saves_get_carried_item_ids(game):
    data = game.model_dump() | {
        "version": "0.4.0",
        "inventory": ["a map case", {"name": "a phone, in hand", "id": "i1"}, {"name": "a wallet"}],
    }
    assert [i.id for i in load_game(data).inventory] == ["i2", "i1", "i3"]


def test_old_saves_get_the_turn_their_chapter_opened(game):
    data = game.model_dump(mode="json") | {"version": "0.4.1"}
    del data["chapter_start_turn"]
    assert load_game(dict(data)).chapter_start_turn == 0  # still in chapter 1
    data["transcript"] = [
        {
            "id": 1,
            "turn": 16,
            "kind": "step",
            "step": {"name": "arc_planner", "title": "", "status": "done"},
        },
        {
            "id": 2,
            "turn": 31,
            "kind": "step",
            "step": {"name": "arc_planner", "title": "", "status": "done"},
        },
    ]
    raw = upgrade_game(dict(data))
    assert raw["chapter_start_turn"] == 31


def test_old_saves_in_their_finale_stay_staged_with_the_ending_open(game):
    data = game.model_dump(mode="json") | {"version": "0.4.1", "arc_state": "finale"}
    del data["finale_staged"]
    assert not load_game(dict(data)).finale_staged  # the finale had only begun
    staged = load_game(data | {"finale_ending": "Everyone on the Boat"})
    assert staged.finale_staged and staged.finale_ending == ""
    ended = data | {"arc_state": "awaiting_choice", "finale_ending": "Everyone on the Boat"}
    assert load_game(ended).finale_ending == "Everyone on the Boat"
