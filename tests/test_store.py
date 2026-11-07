"""Swipes, forks, saved players and single-card ingestion, driven through the HTTP API."""

import asyncio
import time
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from agentic_tavern import config, ingest, server
from agentic_tavern.cards import NormalizedCard
from agentic_tavern.game import engine, routes, store
from agentic_tavern.llm import LLMConfigError
from agentic_tavern.models import PlayerProfile, SessionState


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "GAMES_DIR", tmp_path / "games")
    monkeypatch.setattr(config, "PLAYERS_DIR", tmp_path / "players")
    monkeypatch.setattr(ingest, "RUNS_DIR", tmp_path / "runs")
    monkeypatch.setattr(routes, "_games", {})

    async def detect_context():
        return None

    async def status(*, refresh=False):
        state = "auth_error" if refresh else "ok"
        return {
            "planner": {"status": state, "message": "x"},
            "writer": {"status": state, "message": "x"},
        }

    fake_models = SimpleNamespace(
        describe=lambda: {"single_model": True}, detect_context=detect_context, status=status
    )
    monkeypatch.setattr(routes, "models_client", lambda: fake_models)
    outcomes = iter(f"outcome {i}" for i in range(100))

    async def fake_turn(game, text, models):  # a whole turn, minus the LLMs: a new outcome each run
        game.turn += 1
        engine._add(game, "player", text=text)
        engine._add(game, "prose", text=next(outcomes))
        await asyncio.sleep(0.01)

    monkeypatch.setattr(engine, "run_turn", fake_turn)
    with TestClient(server.app) as c:
        yield c


def wait(client, game_id):
    for _ in range(200):
        g = client.get(f"/api/games/{game_id}").json()
        if not g["busy"]:
            return g
        time.sleep(0.01)
    raise AssertionError("turn did not finish")


def prose(g):
    return [e["text"] for e in g["entries"] if e["kind"] == "prose"]


def new_game(client: TestClient, base: SessionState) -> str:
    game = engine.new_game(base, "")
    engine._add(game, "narration", text="the opening")  # turns are refused until the opening exists
    store.save(game)
    return game.game_id


def play(client, gid, text):
    assert client.post(f"/api/games/{gid}/turn", json={"text": text}).status_code == 202
    return wait(client, gid)


def test_reroll_and_swipe_between_variants(client, base_state):
    gid = new_game(client, base_state)
    play(client, gid, "hello")
    g = play(client, gid, "give it back")
    assert prose(g) == ["outcome 0", "outcome 1"] and g["world"]["swipe_count"] == 1

    assert client.post(f"/api/games/{gid}/reroll").status_code == 202
    g = wait(client, gid)
    assert prose(g) == [
        "outcome 0",
        "outcome 2",
    ]  # turn 2 re-run from its pre-turn state, same input
    assert [e["text"] for e in g["entries"] if e["kind"] == "player"] == ["hello", "give it back"]
    assert (g["world"]["swipe_index"], g["world"]["swipe_count"], g["world"]["turn"]) == (1, 2, 2)

    client.post(f"/api/games/{gid}/reroll")
    g = wait(client, gid)
    assert prose(g)[-1] == "outcome 3" and g["world"]["swipe_count"] == 3

    epoch = g["epoch"]
    r = client.post(f"/api/games/{gid}/swipe", json={"index": 0})
    assert r.json() == {"index": 0, "count": 3}
    g = client.get(f"/api/games/{gid}").json()
    assert (
        prose(g) == ["outcome 0", "outcome 1"]
        and g["world"]["swipe_index"] == 0
        and g["epoch"] > epoch
    )
    assert client.post(f"/api/games/{gid}/swipe", json={"index": 3}).status_code == 400

    # playing on from the chosen variant drops the others; undo then returns to it
    g = play(client, gid, "next")
    assert prose(g) == ["outcome 0", "outcome 1", "outcome 4"] and g["world"]["swipe_count"] == 1
    assert client.post(f"/api/games/{gid}/swipe", json={"index": 1}).status_code == 400
    client.post(f"/api/games/{gid}/undo")
    g = client.get(f"/api/games/{gid}").json()
    assert (
        prose(g) == ["outcome 0", "outcome 1"]
        and g["world"]["last_action"]["text"] == "give it back"
    )


def test_undo_drops_variants(client, base_state):
    gid = new_game(client, base_state)
    play(client, gid, "hello")
    client.post(f"/api/games/{gid}/reroll")
    wait(client, gid)
    client.post(f"/api/games/{gid}/undo")
    g = client.get(f"/api/games/{gid}").json()
    assert g["world"]["turn"] == 0 and (g["world"]["swipe_index"], g["world"]["swipe_count"]) == (
        0,
        1,
    )
    assert client.post(f"/api/games/{gid}/reroll").status_code == 400  # nothing before the opening


def test_reroll_works_for_saves_without_last_action(client, base_state):
    gid = new_game(client, base_state)
    play(client, gid, "hello")
    game = routes._games[gid]
    game.last_action = None  # as in a 0.2.0 save
    client.post(f"/api/games/{gid}/reroll")
    g = wait(client, gid)
    assert [e["text"] for e in g["entries"] if e["kind"] == "player"] == ["hello"] and g["world"][
        "swipe_count"
    ] == 2


def test_fork_at_a_middle_turn_and_now(client, base_state):
    gid = new_game(client, base_state)
    for text in ("one", "two", "three"):
        play(client, gid, text)

    r = client.post(f"/api/games/{gid}/fork", json={"turn": 1})
    fid = r.json()["game_id"]
    assert fid != gid
    f = client.get(f"/api/games/{fid}").json()
    assert (
        f["world"]["turn"] == 1
        and prose(f) == ["outcome 0"]
        and f["world"]["title"].endswith("· fork @ turn 1")
    )
    # undo inside the fork stays inside the fork
    assert client.post(f"/api/games/{fid}/undo").json() == {"turn": 0}
    assert client.get(f"/api/games/{fid}").json()["world"]["game_id"] == fid
    assert prose(client.get(f"/api/games/{gid}").json()) == [
        "outcome 0",
        "outcome 1",
        "outcome 2",
    ]  # original untouched

    now = client.post(f"/api/games/{gid}/fork", json={}).json()
    assert client.get(f"/api/games/{now['game_id']}").json()["world"]["turn"] == 3
    assert client.post(f"/api/games/{gid}/fork", json={"turn": 9}).status_code == 400
    titles = [g["title"] for g in client.get("/api/games").json()]
    assert sum("fork @ turn" in t for t in titles) == 2


def test_player_library(client):
    assert client.get("/api/players").json() == []
    kael = PlayerProfile(name="Kael", pronouns="he/him").model_dump()
    assert client.put("/api/players/kael", json=kael).status_code == 200
    client.put("/api/players/v", json=PlayerProfile(name="V").model_dump())
    players = client.get("/api/players").json()
    assert [p["slug"] for p in players] == ["kael", "v"] and players[0]["profile"][
        "pronouns"
    ] == "he/him"
    assert client.put("/api/players/..%2Fescape", json=kael).status_code in (400, 404)
    assert client.delete("/api/players/v").status_code == 200
    assert client.delete("/api/players/v").status_code == 404


def test_single_card_ingestion_adds_to_the_run_of_the_same_player(client, monkeypatch):
    cards = {
        cid: SimpleNamespace(card_id=cid, name=cid, source_file=f"{cid}.png") for cid in ("a", "b")
    }
    monkeypatch.setattr(server, "_cards", lambda: cards)
    monkeypatch.setattr(server, "load_llm_config", lambda: None)
    monkeypatch.setattr(server, "LLMClient", lambda cfg: None)

    async def fake_ingest(cards, states, llm, *, force_refresh, run_dir):
        for s in states.values():
            ingest.save_state(run_dir, s)

    monkeypatch.setattr(server, "ingest_all", fake_ingest)
    kael = PlayerProfile(name="Kael").model_dump()

    def ingest_cards(card_ids, player, run_id=None):
        r = client.post(
            "/api/ingest", json={"player": player, "card_ids": card_ids, "run_id": run_id}
        ).json()
        for _ in range(100):
            if client.get(f"/api/jobs/{r['job_id']}").json()["done"]:
                return r
            time.sleep(0.01)
        raise AssertionError("ingestion did not finish")

    first = ingest_cards(["a"], kael)
    assert not first["added_to_run"]
    second = ingest_cards(["b"], kael, run_id=first["run_id"])
    assert second["added_to_run"] and second["run_id"] == first["run_id"]
    run = client.get(f"/api/runs/{first['run_id']}").json()
    assert sorted(s["card_id"] for s in run["states"]) == ["a", "b"]

    other = ingest_cards(["b"], PlayerProfile(name="V").model_dump(), run_id=first["run_id"])
    assert not other["added_to_run"] and other["run_id"] != first["run_id"]
    assert client.get("/api/runs").json()[0]["player"]["name"] in ("Kael", "V")


# --- 0.3.3: a failed opening can be retried; alternate openings; model status ---------------------------------


def ingested_run(base_state: SessionState) -> None:
    ingest.save_state(ingest.start_run(base_state.player, "run1"), base_state)


def test_a_failed_opening_can_be_retried(client, base_state, monkeypatch):
    ingested_run(base_state)
    attempts = []

    async def fake_start(game, models, card=None):
        attempts.append(card)
        await asyncio.sleep(0.01)
        if len(attempts) == 1:
            msg = "planner (m @ http://x/v1, from models.toml): authentication failed (401)"
            raise LLMConfigError(msg)
        engine._add(game, "prose", text="the opening")

    monkeypatch.setattr(engine, "start_game", fake_start)
    gid = client.post("/api/games", json={"run_id": "run1", "card_id": "test-card"}).json()[
        "game_id"
    ]
    g = wait(client, gid)
    assert any("authentication failed" in e["text"] for e in g["entries"] if e["kind"] == "system")
    assert client.post(f"/api/games/{gid}/turn", json={"text": "hi"}).status_code == 409
    assert client.post(f"/api/games/{gid}/retry-start").status_code == 202
    g = wait(client, gid)
    assert prose(g) == ["the opening"] and not [e for e in g["entries"] if e["kind"] == "system"]
    assert g["world"]["game_id"] == gid
    assert client.post(f"/api/games/{gid}/retry-start").status_code == 409  # already written
    assert prose(play(client, gid, "hi")) == ["the opening", "outcome 0"]


def test_a_game_starts_from_the_chosen_opening(client, base_state, monkeypatch):
    ingested_run(base_state)
    started = []

    async def fake_start(game, models, card=None):
        started.append((game.greeting, game.card_first_mes, card))

    monkeypatch.setattr(engine, "start_game", fake_start)
    body = {"run_id": "run1", "card_id": "test-card", "greeting": 1}
    assert (
        client.post("/api/games", json=body).status_code == 404
    )  # no card file: first opening only
    card = NormalizedCard(
        card_id="test-card",
        source_file="t.png",
        spec="v2",
        name="Test",
        first_mes="Bar.",
        alternate_greetings=["Roof."],
    )
    monkeypatch.setattr(routes, "_card", lambda _card_id: card)
    assert client.post("/api/games", json=body | {"greeting": 2}).status_code == 400
    gid = client.post("/api/games", json=body).json()["game_id"]
    wait(client, gid)
    assert started == [(1, "Roof.", card)]


def test_models_status_endpoint(client):
    r = client.get("/api/models/status").json()
    assert r["roles"]["planner"]["status"] == "ok" and r["models"] == {"single_model": True}
    assert client.get("/api/models/status?refresh=true").json()["roles"]["writer"]["status"] == (
        "auth_error"
    )
