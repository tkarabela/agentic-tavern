"""The optional [nlp] checks: config, memory recall, names, agency and moment hints (fake models), and, with
TAVERN_NLP_TESTS=1 and the nlp extra installed, the real models."""

import asyncio
import os
import subprocess
import sys

import pytest

from agentic_tavern import nlp
from agentic_tavern.game import knowledge as K
from agentic_tavern.game import prompts as P
from agentic_tavern.game import story
from agentic_tavern.game.context import TurnContext
from agentic_tavern.game.llm_schemas import AcceptedEvent, Adjudication, PlayerAction
from agentic_tavern.game.stages.actors import recall
from agentic_tavern.game.stages.commit import commit, not_cast
from agentic_tavern.game.state import EventRecord, GameState
from agentic_tavern.settings import GameSettings, NlpSettings, Paths, Settings

SMALL = GameSettings(10, 5, 0)
MEMORY = NlpSettings(memory=True, memory_recent=5, memory_chunk=5)


@pytest.fixture
def game(base_state) -> GameState:
    return story.new_game(base_state, "first message")


def add_events(game: GameState, n: int, who: str = "lucy") -> None:
    for i in range(1, n + 1):
        rec = EventRecord(id=f"x{i}", description=f"event {i}", witness_ids=[who])
        game.ledger.append(rec)
        game.knowledge[who].append(rec.id)


# --- memory ---------------------------------------------------------------------------------------


def test_recall_fills_the_cap_budget_beyond_a_shorter_recent_window(game):
    add_events(game, 20)
    older, k = K.recall_candidates(game, "lucy", SMALL, MEMORY)
    assert [e.id for e in older] == [
        f"x{i}" for i in range(1, 16)
    ] and k == 5  # budget 10 = 5 recent + 5
    recalled = [older[0], older[3]]
    text = P.known_events(game, "lucy", SMALL, recalled, nlp=MEMORY)
    assert "event 16" in text and "event 15" not in text and "event 1\n" not in text + "\n"
    assert text.startswith(
        "(…15 older events"
    )  # all 15 older ones (recalled ones too: a stable prefix)
    action = PlayerAction(summary="x", observable_by_npcs="Kael asks about event 1.")
    prompt = P.actor_user(game, "lucy", action, recalled, settings=SMALL, nlp=MEMORY)
    assert prompt.index("OLDER EVENTS YOU NOW RECALL") < prompt.index("JUST NOW")
    assert "- [x1] event 1\n- [x4] event 4" in prompt
    assert prompt.startswith(
        P.actor_user(game, "lucy", action, [older[5]], settings=SMALL, nlp=MEMORY).split(
            "OLDER EVENTS"
        )[0][:200]
    )
    # under the budget everything is listed, as without the feature
    assert "OLDER EVENTS" not in P.actor_user(
        game, "lucy", action, None, settings=SMALL, nlp=MEMORY
    )


def test_recall_ranks_older_events_and_falls_back_without_a_model(game, monkeypatch, tmp_path):
    ctx = TurnContext(None, Settings(paths=Paths.under(tmp_path), game=SMALL, nlp=MEMORY))  # type: ignore[arg-type]
    add_events(game, 20)
    action = PlayerAction(summary="x", observable_by_npcs="Kael asks about event 7.")
    monkeypatch.setattr(
        nlp, "rank", lambda s, cache, q, docs: [1.0 if d == "event 7" else 0.0 for d in docs]
    )
    recalled, trace = asyncio.run(recall(game, ctx, ["lucy", "maine"], action))
    assert "x7" in [e.id for e in recalled["lucy"]] and len(recalled["lucy"]) == 5
    assert "x7" in trace["lucy"]["recalled"] and recalled["maine"] == []
    monkeypatch.setattr(nlp, "rank", lambda s, cache, q, docs: None)  # unavailable: the plain cap
    recalled, _ = asyncio.run(recall(game, ctx, ["lucy"], action))
    assert "lucy" not in recalled


# --- names ----------------------------------------------------------------------------------------


def test_ner_names_add_to_the_heuristic_never_replace_it(game):
    game.turn = 1
    told = Adjudication(accepted_events=[AcceptedEvent(description="Kael mentions Ottoline Vask")])

    def recorded(speech: str, names: list[str] | None) -> int:
        n = len(game.ledger)
        action = PlayerAction(summary="x", speech=speech)
        commit(game, {}, told, action, names=None if names is None else {speech: names})
        return len(game.ledger) - n - 1  # beyond the accepted event: the backstop's player event

    assert recorded("Lucy, my mentor was Ottoline Vask.", ["Lucy", "Ottoline Vask"]) == 0
    # a one-word name opening a sentence: only NER sees it
    assert recorded("Harrowmere is where I grew up.", None) == 0
    assert recorded("Harrowmere is where I grew up.", ["Harrowmere"]) == 1
    # a coined name NER misses: the heuristic still catches it
    assert recorded("I keep the Ashwren Page in my boot.", []) == 1
    assert not_cast(["Lucy Kushinada", "Kael", "Vask"], ["Lucy Kushinada", "Kael"]) == ["Vask"]


# --- agency and moments ---------------------------------------------------------------------------


def test_moment_hypotheses_name_the_actor():
    assert nlp.moment_hypotheses(
        "Lucy", "Leans in", "asks what it is worth", "Name it", "Kael"
    ) == [
        "Lucy leans in",
        "Lucy says asks what it is worth",
        'Lucy says "Name it"',
    ]
    assert (
        nlp.third_person("You lift your cup.", "Kael") == "Kael lift Kael's cup."
    )  # crude, but NLI copes


# --- the real models (slow; opt in) ---------------------------------------------------------------

real = pytest.mark.skipif(
    os.environ.get("TAVERN_NLP_TESTS") != "1",
    reason="set TAVERN_NLP_TESTS=1 (needs the nlp extra and models)",
)


@real
def test_real_models(tmp_path):
    s = NlpSettings()
    assert "Harrowmere" in (
        nlp.names(s, "My mentor came from Harrowmere, near the Tern Reach.") or []
    )
    hits = nlp.agency(
        s, "Lucy waits. You nod and draw your knife. You see her smile.", "Kael", "I wait."
    )
    assert hits == ["You nod and draw your knife."]
    scores = nlp.moment_scores(
        s,
        "Lucy leans in and asks what the shard is worth.",
        "Kael",
        [["Lucy leans in"], ["Maine fires a shotgun at the ceiling"]],
    )
    assert (
        scores is not None
        and scores[0] is not None
        and scores[1] is not None
        and scores[0] < scores[1]
    )
    sims = nlp.rank(
        s,
        tmp_path,
        "Lucy, what did I tell you about my mentor?",
        ["Kael says his mentor is Vask", "It rains"],
    )
    assert sims is not None and sims[0] > sims[1]


# --- the embeddings cache ------------------------------------------------------------------------


def _vectors(n: int) -> dict:
    np = pytest.importorskip("numpy")
    return {f"k{i}": np.full(4, i, dtype=np.float32) for i in range(n)}


def test_the_embeddings_cache_round_trips_and_leaves_no_temp_file(tmp_path):
    store = nlp.EmbeddingCache(tmp_path / "embeddings" / "model.npz")
    assert store.load() == {}
    assert store.save(_vectors(3))
    assert sorted(store.load()) == ["k0", "k1", "k2"] and store.load()["k2"][0] == 2
    assert [p.name for p in store.path.parent.iterdir()] == ["model.npz"]


def test_an_unreadable_embeddings_cache_loads_empty(tmp_path):
    path = tmp_path / "model.npz"
    path.write_bytes(b"PK\x03\x04 not a zip")
    assert nlp.EmbeddingCache(path).load() == {}


def test_a_contended_rename_is_retried(tmp_path, monkeypatch):
    store = nlp.EmbeddingCache(tmp_path / "model.npz")
    monkeypatch.setattr(nlp.EmbeddingCache, "RENAME_WAIT", 0)
    real, calls = type(tmp_path).replace, []

    def replace(self, target):
        calls.append(target)
        if len(calls) < 3:
            raise PermissionError(13, "the file is open in another process")
        return real(self, target)

    monkeypatch.setattr(type(tmp_path), "replace", replace)
    assert store.save(_vectors(2)) and len(calls) == 3
    assert sorted(store.load()) == ["k0", "k1"]


def test_a_cache_write_that_keeps_failing_is_skipped_and_keeps_the_old_cache(
    tmp_path, monkeypatch, caplog
):
    store = nlp.EmbeddingCache(tmp_path / "model.npz")
    assert store.save(_vectors(1))
    monkeypatch.setattr(nlp.EmbeddingCache, "RENAME_WAIT", 0)

    def replace(self, target):
        raise PermissionError(13, "the file is open in another process")

    monkeypatch.setattr(type(tmp_path), "replace", replace)
    assert not store.save(_vectors(5))
    assert "was not written" in caplog.text
    assert sorted(store.load()) == ["k0"]
    assert [p.name for p in tmp_path.iterdir()] == ["model.npz"]


def test_concurrent_writers_of_one_cache_never_raise(tmp_path):
    """Four processes writing one cache at once (parallel replays of one worktree): TASK-069's reproducer."""
    pytest.importorskip("numpy")
    writer = (
        "import sys, numpy as np\n"
        "from pathlib import Path\n"
        "from agentic_tavern.nlp import EmbeddingCache\n"
        "store = EmbeddingCache(Path(sys.argv[1]))\n"
        "cache = store.load()\n"
        "for i in range(25):\n"
        "    cache[f'{sys.argv[2]}-{i}'] = np.zeros(256, dtype=np.float32)\n"
        "    store.save(cache)\n"
    )
    path = tmp_path / "embeddings" / "model.npz"
    procs = [
        subprocess.Popen(  # noqa: S603 - our own interpreter and script
            [sys.executable, "-c", writer, str(path), f"p{i}"], stderr=subprocess.PIPE, text=True
        )
        for i in range(4)
    ]
    errors = [p.communicate()[1] for p in procs]
    assert [p.returncode for p in procs] == [0, 0, 0, 0], errors
    assert len(nlp.EmbeddingCache(path).load()) >= 25  # the last writer's, with what it loaded
    assert [p.name for p in path.parent.iterdir()] == ["model.npz"]
