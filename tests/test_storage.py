"""The file stores: games (saves, snapshots, undo), runs and the ingestion cache."""

import pytest

from agentic_tavern.game import transcript
from agentic_tavern.llm.trace import LLMCall
from agentic_tavern.models import CardAnalysis, CastEntry
from agentic_tavern.storage import CardCache, GameStore, RunStore
from agentic_tavern.storage.files import checked_id


def test_store_roundtrip_and_undo(game, tmp_path):
    store = GameStore(tmp_path)
    game.turn_summaries[1] = "x"
    store.save(game)
    store.snapshot(game)  # before turn 1
    game.turn = 1
    transcript.add_system(game, "after turn 1")
    store.save(game)
    loaded = store.load(game.game_id)
    assert loaded is not None
    assert loaded.turn == 1 and loaded.turn_summaries == {1: "x"}
    previous = store.pop_snapshot(game)
    assert previous is not None
    assert previous.turn == 0 and all(e.text != "after turn 1" for e in previous.transcript)
    assert store.pop_snapshot(previous) is None
    assert store.list()[0]["game_id"] == game.game_id


def test_ids_that_are_not_plain_names_are_refused(tmp_path):
    for bad in ("../x", "a/b", "", "a b", "a.json"):
        with pytest.raises(FileNotFoundError):
            checked_id(bad)
    assert checked_id("Lucy_2-x") == "Lucy_2-x"
    with pytest.raises(FileNotFoundError):
        RunStore(tmp_path).get("..")
    with pytest.raises(FileNotFoundError):
        GameStore(tmp_path).load("../games")


def test_a_run_keeps_its_player_states_and_openings(base_state, tmp_path):
    runs = RunStore(tmp_path)
    assert runs.list() == [] and runs.player("nope") is None
    run = runs.start(base_state.player)
    with pytest.raises(FileNotFoundError):
        runs.get("20990101-000000")

    run.save_state(base_state)
    other = base_state.model_copy(update={"card_id": "other-card"})
    run.save_state(other)
    alternate = base_state.model_copy(update={"greeting": 2, "card_first_mes": "the second"})
    run.save_opening(alternate)

    again = runs.get(run.run_id)
    assert again.player() == base_state.player == runs.player(run.run_id)
    assert [s.card_id for s in again.states()] == [
        "other-card",
        "test-card",
    ]  # openings are not states
    assert again.load_opening("test-card", 2) == alternate
    assert again.load_opening("test-card", 1) is None
    (again.path / "openings" / "test-card.3.json").write_text("{not json", encoding="utf-8")
    assert again.load_opening("test-card", 3) is None  # unreadable: prepared again
    again.clear_openings("test-card")
    assert again.load_opening("test-card", 2) is None
    assert runs.list() == [
        {"run_id": run.run_id, "player_name": "Kael", "player": base_state.player, "cards": 2}
    ]


def test_run_ids_are_never_reused(base_state, tmp_path):
    runs = RunStore(tmp_path)
    first = runs.start(base_state.player).run_id
    second = runs.start(base_state.player).run_id
    assert second != first  # within the same second: suffixed
    assert len(runs.list()) == 2


def test_the_card_cache_keeps_the_player_independent_stages(base_state, tmp_path):
    cache = CardCache(tmp_path, version="v9")
    assert cache.load("test-card") is None
    analysis = CardAnalysis(cast=[CastEntry(name="Lucy Kushinada", role="primary")])
    trace = [
        LLMCall(stage="analyze", label="analyze", ok=True),
        LLMCall(stage="player", label="player", ok=True),  # player-dependent: not cached
    ]
    cache.save("test-card", analysis, base_state.characters, trace)

    loaded = cache.load("test-card")
    assert loaded is not None
    got_analysis, characters, calls = loaded
    assert got_analysis == analysis and characters == base_state.characters
    assert [(c.stage, c.cached) for c in calls] == [("analyze", True)]
    assert CardCache(tmp_path, version="v10").load("test-card") is None  # new prompts: a miss
    (tmp_path / "test-card.v9.json").write_text('{"analysis": {}}', encoding="utf-8")
    assert cache.load("test-card") is None  # damaged: a miss, not an error
