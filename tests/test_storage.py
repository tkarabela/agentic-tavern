"""The file stores: games (saves, snapshots, undo), runs and the ingestion cache."""

import json
import shutil

import pytest

from agentic_tavern import provenance
from agentic_tavern.game import transcript
from agentic_tavern.game.enums import EntryKind
from agentic_tavern.game.state import StepInfo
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


def _step(game, name, *contents):
    """Add a step entry with one call per content."""
    calls = [LLMCall(stage=name, messages=[{"role": "user", "content": c}]) for c in contents]
    return transcript.add(game, EntryKind.STEP, step=StepInfo(name=name, calls=calls))


def _contents(store, game_id, entry):
    return [c.messages[0]["content"] for c in store.calls(game_id, entry)]


def test_llm_calls_live_in_trace_files_not_in_the_states(game, tmp_path):
    store = GameStore(tmp_path)
    seed = _step(game, "seed", "a", "b")
    store.save(game)
    raw = json.loads((tmp_path / game.game_id / "state.json").read_text(encoding="utf-8"))
    saved = raw["transcript"][seed.id]["step"]
    assert "calls" not in saved and saved["call_count"] == 2 and saved["trace"]
    assert (tmp_path / game.game_id / "traces" / "turn-0.jsonl").exists()

    loaded = store.load(game.game_id)
    entry = loaded.transcript[seed.id]
    assert entry.step is not None and entry.step.calls == [] and entry.step.call_count == 2
    assert _contents(store, game.game_id, entry) == ["a", "b"]

    store.save(game)  # nothing new: nothing appended
    lines = (tmp_path / game.game_id / "traces" / "turn-0.jsonl").read_text(encoding="utf-8")
    assert len(lines.splitlines()) == 2  # the engine line, then the step's


def test_a_trace_file_names_the_engine_that_wrote_it(game, tmp_path, monkeypatch):
    store = GameStore(tmp_path)
    path = tmp_path / game.game_id / "traces" / "turn-0.jsonl"
    first = {"version": "0.4.1", "commit": "a" * 40, "dirty": False}
    monkeypatch.setattr(provenance, "engine", lambda: first)
    seed = _step(game, "seed", "a")
    store.save(game)
    _step(game, "ingest", "b")
    store.save(game)  # the same engine again: not named twice
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    assert [r["key"] == "engine" for r in rows] == [True, False, False]
    assert rows[0]["engine"] == first

    second = first | {"commit": "b" * 40, "dirty": True}
    monkeypatch.setattr(provenance, "engine", lambda: second)
    _step(game, "opening", "c")
    store.save(game)  # another engine continues the turn: the boundary is in the file
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    assert [r.get("engine", {}).get("commit", "")[:1] for r in rows] == ["a", "", "", "b", ""]
    # the engine lines are not a step's calls
    assert _contents(store, game.game_id, store.load(game.game_id).transcript[seed.id]) == ["a"]


def test_swipe_variants_of_a_turn_keep_their_own_calls(game, tmp_path):
    store = GameStore(tmp_path)
    store.save(game)
    store.snapshot(game)  # before turn 1
    game.turn = 1
    first = _step(game, "director", "first try")
    store.save_variant(game, 0)
    retry = store.load_snapshot(game, 1)
    assert retry is not None
    retry.seq = game.seq + 1  # as GameSessions._replace does
    retry.turn = 1
    second = _step(retry, "director", "second try")
    assert first.id == second.id  # the same entry id in both variants
    store.save_variant(retry, 1)

    v0, v1 = store.load_variant(game, 0), store.load_variant(game, 1)
    assert v0 is not None and v1 is not None
    assert _contents(store, game.game_id, v0.transcript[first.id]) == ["first try"]
    assert _contents(store, game.game_id, v1.transcript[second.id]) == ["second try"]


def test_old_snapshots_are_pruned_except_scene_starts(game, tmp_path):
    store = GameStore(tmp_path)
    d = tmp_path / game.game_id
    for turn in range(8):
        game.turn = turn
        if turn == 3:
            game.scene_start_turn = (
                3  # turn 3 closed a scene: the state before turn 4 starts the next
            )
        _step(game, "commit", f"turn {turn}")
        store.save(game)
        store.snapshot(game, undo_turns=2)
    names = sorted(p.name for p in d.glob("turn-*.json*"))
    # turn 1: the game's start (scene_start_turn 0); turn 4: the new scene; 7 and 8: the latest two
    assert names == [
        "turn-1.keep.json.gz",
        "turn-4.keep.json.gz",
        "turn-7.json.gz",
        "turn-8.json.gz",
    ]
    assert len(list((d / "traces").glob("*.jsonl"))) == 8  # every turn's calls stay

    game.turn = 8
    assert store.pop_snapshot(game) is not None
    game.turn = 7
    assert store.pop_snapshot(game) is not None
    game.turn = 6
    assert store.pop_snapshot(game) is None  # older than undo_turns
    assert store.load_snapshot(game, 4) is not None

    with pytest.raises(FileNotFoundError, match="no longer kept"):
        store.fork(game, 5)
    forked = store.fork(game, 3)  # the state before turn 4 is kept
    assert forked.turn == 3
    fd = tmp_path / forked.game_id
    assert sorted(p.name for p in fd.glob("turn-*.json*")) == ["turn-1.keep.json.gz"]
    entry = next(e for e in forked.transcript if e.step and e.turn == 2)
    assert _contents(store, forked.game_id, entry) == ["turn 2"]  # the traces came along


def test_saves_with_calls_inside_their_steps_still_load_and_move_them_out(game, tmp_path):
    store = GameStore(tmp_path)
    step = _step(game, "writer", "old")
    store.save(game)
    path = tmp_path / game.game_id / "state.json"
    raw = json.loads(path.read_text(encoding="utf-8"))
    raw["transcript"][step.id]["step"] = {  # as 0.4.0 saved it
        "name": "writer",
        "calls": [{"stage": "writer", "messages": [{"role": "user", "content": "old"}]}],
    }
    path.write_text(json.dumps(raw), encoding="utf-8")
    shutil.rmtree(tmp_path / game.game_id / "traces")

    legacy = store.load(game.game_id)
    assert _contents(store, game.game_id, legacy.transcript[step.id]) == ["old"]
    store.save(legacy)
    again = store.load(game.game_id)
    assert again.transcript[step.id].step.calls == []  # pyrefly: ignore[missing-attribute] - a step entry
    assert _contents(store, game.game_id, again.transcript[step.id]) == ["old"]


def test_snapshots_are_compressed_and_old_plain_ones_still_load(game, tmp_path):
    store = GameStore(tmp_path)
    d = tmp_path / game.game_id
    game.turn, game.scene_start_turn = 2, 0
    store.save(game)
    store.snapshot(game)  # the state before turn 3
    gz = d / "turn-3.json.gz"
    assert gz.exists() and gz.read_bytes()[:2] == b"\x1f\x8b"
    assert (snap := store.load_snapshot(game, 3)) is not None and snap.turn == 2
    # a save from before 0.4.2: a plain snapshot is read, and a new one of the same turn replaces it
    gz.unlink()
    (d / "turn-3.json").write_text(game.model_dump_json(), encoding="utf-8")
    assert (snap := store.load_snapshot(game, 3)) is not None and snap.turn == 2
    store.snapshot(game)
    assert sorted(p.name for p in d.glob("turn-3*")) == ["turn-3.json.gz"]
    game.turn = 3
    popped = store.pop_snapshot(game)
    assert popped is not None and popped.turn == 2 and not list(d.glob("turn-3*"))
