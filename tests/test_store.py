"""Swipes, forks, event streams, saved players and single-card ingestion, driven through the HTTP API."""

import asyncio
import json
import time
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING, cast

import pytest
from fastapi.testclient import TestClient

from agentic_tavern.api import games as games_api
from agentic_tavern.api.app import create_app
from agentic_tavern.api.deps import Services
from agentic_tavern.cards import CardLibrary, NormalizedCard
from agentic_tavern.game import sessions, story, transcript
from agentic_tavern.game.enums import ArcState, EntryKind
from agentic_tavern.game.ids import register
from agentic_tavern.game.state import StepInfo
from agentic_tavern.llm.client import LLMConfigError
from agentic_tavern.llm.trace import LLMCall
from agentic_tavern.models import CastRole, PlayerProfile, SessionState
from agentic_tavern.settings import Paths
from tests.fakes import model_info

if TYPE_CHECKING:
    from agentic_tavern.llm.models import Models
    from agentic_tavern.storage import GameStore

MODEL = model_info("m", source="tavern.toml", recommended_context=16384)
DESCRIBED = {"planner": MODEL, "writer": MODEL, "single_model": True}


class FakeCards(CardLibrary):
    def __init__(self, cards):
        super().__init__(Path("unused"))
        self.cards = {c.card_id: c for c in cards}

    def load(self):
        return list(self.cards.values()), {}


@pytest.fixture
def services(tmp_path, monkeypatch):

    async def detect_context():
        return None

    async def status(*, refresh=False):
        state = "auth_error" if refresh else "ok"
        return {
            "planner": {"status": state, "message": "x"},
            "writer": {"status": state, "message": "x"},
        }

    fake_models = SimpleNamespace(
        describe=lambda: DESCRIBED, detect_context=detect_context, status=status, planner=None
    )
    outcomes = iter(f"outcome {i}" for i in range(100))

    async def fake_turn(game, text, models):  # a whole turn, minus the LLMs: a new outcome each run
        game.turn += 1
        transcript.add(game, EntryKind.PLAYER, text=text)
        transcript.add(game, EntryKind.PROSE, text=next(outcomes))
        await asyncio.sleep(0.01)

    monkeypatch.setattr(sessions, "run_turn", fake_turn)
    return Services.under(
        Paths.under(tmp_path), models=cast("Models", fake_models), cards=FakeCards([])
    )


@pytest.fixture
def client(services):
    with TestClient(create_app(services)) as c:
        yield c


def wait(client, game_id):
    for _ in range(200):
        g = client.get(f"/api/games/{game_id}").json()
        if not g["busy"]:
            return g
        time.sleep(0.01)
    raise AssertionError("turn did not finish")


def prose(g, *, opening=False):
    """The prose passages of the game's turns (and its opening, turn 0, with ``opening``)."""
    return [e["text"] for e in g["entries"] if e["kind"] == "prose" and (opening or e["turn"] > 0)]


def saved_game(store: GameStore, base: SessionState) -> str:
    game = story.new_game(base, "")
    # turns are refused until the opening exists
    transcript.add(game, EntryKind.NARRATION, text="the opening")
    store.save(game)
    return game.game_id


def play(client, gid, text):
    assert client.post(f"/api/games/{gid}/turn", json={"text": text}).status_code == 202
    return wait(client, gid)


def test_a_status_poll_answers_within_a_second_while_a_slow_step_runs(
    client, services, base_state, monkeypatch
):
    """TASK-081: a turn's slow step (a 5 s model call here) does not hold the poll a player's page sends; the poll does
    not wait for the turn, its save or its record lane (EXP-105.F4: over 60 s at turn 274)."""
    gid = saved_game(services.storage.games, base_state)

    async def slow_turn(game, text, models):
        game.turn += 1
        transcript.add(game, EntryKind.PLAYER, text=text)
        game.current_step = "a slow step"
        game.touch()
        await asyncio.to_thread(time.sleep, 5)  # as a model call: the loop is free meanwhile
        transcript.add(game, EntryKind.PROSE, text="done")

    monkeypatch.setattr(sessions, "run_turn", slow_turn)
    assert client.post(f"/api/games/{gid}/turn", json={"text": "go"}).status_code == 202
    epoch = client.get(f"/api/games/{gid}").json()["epoch"]
    answers, busy = [], 0
    started = time.perf_counter()
    while time.perf_counter() - started < 8:
        t0 = time.perf_counter()
        light = client.get(f"/api/games/{gid}?since=999999999&epoch={epoch}").json()
        answers.append(time.perf_counter() - t0)
        if not light["busy"]:
            break
        busy += 1
        time.sleep(0.25)
    assert busy >= 10  # polled throughout the step
    assert max(answers) < 1.0
    assert prose(wait(client, gid)) == ["done"]


def test_reroll_and_swipe_between_variants(client, services, base_state):
    gid = saved_game(services.storage.games, base_state)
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


def test_make_actor_runs_in_the_background_with_the_brief(
    client, services, base_state, monkeypatch
):
    calls = []

    async def fake_promote(
        game, ctx, cid, brief="", *, manual=False
    ):  # the planner call, minus the LLM
        calls.append((cid, brief, manual))
        await asyncio.sleep(0.01)
        game.extras[0].role = CastRole.SECONDARY

    monkeypatch.setattr(sessions, "promote_character", fake_promote)
    game = story.new_game(base_state, "")
    transcript.add(game, EntryKind.NARRATION, text="the opening")
    register(game, "Patrick", "a classmate")
    register(game, "Daniel", "another classmate")
    services.storage.games.save(game)
    gid = game.game_id

    url = f"/api/games/{gid}/characters/patrick/make-actor"
    r = client.post(url, json={"brief": "Lucy's ex lab partner."})
    assert r.status_code == 202
    g = wait(client, gid)
    assert calls == [("patrick", "Lucy's ex lab partner.", True)]
    assert g["world"]["extras"][0]["role"] == "secondary"
    assert client.post(url, json={}).status_code == 409  # already an actor
    assert client.post(f"/api/games/{gid}/characters/lucy/make-actor", json={}).status_code == 404
    long = client.post(url.replace("patrick", "daniel"), json={"brief": "x" * 5000})
    assert long.status_code == 400  # longer than MAX_BRIEF


def test_undo_drops_variants(client, services, base_state):
    gid = saved_game(services.storage.games, base_state)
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


def test_reroll_works_for_saves_without_last_action(client, services, base_state):
    gid = saved_game(services.storage.games, base_state)
    play(client, gid, "hello")
    path = services.storage.games.root / gid / "state.json"
    raw = json.loads(path.read_text(encoding="utf-8"))
    raw.update(version="0.2.0", last_action=None)  # 0.2.0 saved no last_action
    path.write_text(json.dumps(raw), encoding="utf-8")
    services.games._games.pop(gid)  # read it again, as after a restart
    client.post(f"/api/games/{gid}/reroll")
    g = wait(client, gid)
    assert [e["text"] for e in g["entries"] if e["kind"] == "player"] == ["hello"] and g["world"][
        "swipe_count"
    ] == 2


def test_fork_at_a_middle_turn_and_now(client, services, base_state):
    gid = saved_game(services.storage.games, base_state)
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


def test_single_card_ingestion_adds_to_the_run_of_the_same_player(client, services):
    services.cards.cards = {
        cid: NormalizedCard(card_id=cid, name=cid, source_file=f"{cid}.png", spec="v2")
        for cid in ("a", "b")
    }

    async def fake_ingest(cards, states, llm, *, force_refresh, run, cache):
        for s in states.values():
            run.save_state(s)

    services.jobs.runner = fake_ingest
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


def ingested_run(services: Services, base_state: SessionState) -> None:
    services.storage.runs.start(base_state.player, "run1").save_state(base_state)


def test_a_failed_opening_can_be_retried(client, services, base_state, monkeypatch):
    ingested_run(services, base_state)
    attempts = []

    async def fake_start(game, models, card=None):
        attempts.append(card)
        await asyncio.sleep(0.01)
        if len(attempts) == 1:
            msg = "planner (m @ http://x/v1, from tavern.toml): authentication failed (401)"
            raise LLMConfigError(msg)
        transcript.add(game, EntryKind.PROSE, text="the opening")

    monkeypatch.setattr(sessions, "start_game", fake_start)
    gid = client.post("/api/games", json={"run_id": "run1", "card_id": "test-card"}).json()[
        "game_id"
    ]
    g = wait(client, gid)
    assert any("authentication failed" in e["text"] for e in g["entries"] if e["kind"] == "system")
    assert client.post(f"/api/games/{gid}/turn", json={"text": "hi"}).status_code == 409
    assert client.post(f"/api/games/{gid}/retry-start").status_code == 202
    g = wait(client, gid)
    assert prose(g, opening=True) == ["the opening"] and not [
        e for e in g["entries"] if e["kind"] == "system"
    ]
    assert g["world"]["game_id"] == gid
    assert client.post(f"/api/games/{gid}/retry-start").status_code == 409  # already written
    assert prose(play(client, gid, "hi"), opening=True) == ["the opening", "outcome 0"]


def test_a_game_starts_from_the_chosen_opening(client, services, base_state, monkeypatch):
    ingested_run(services, base_state)
    started = []

    async def fake_start(game, models, card=None):
        started.append((game.greeting, game.card_first_mes, card))

    monkeypatch.setattr(sessions, "start_game", fake_start)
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
    services.cards.cards = {card.card_id: card}
    assert client.post("/api/games", json=body | {"greeting": 2}).status_code == 400
    gid = client.post("/api/games", json=body).json()["game_id"]
    wait(client, gid)
    assert started == [(1, "Roof.", card)]


def test_models_status_endpoint(client):
    r = client.get("/api/models/status").json()
    assert r["roles"]["planner"]["status"] == "ok" and r["models"] == DESCRIBED
    assert client.get("/api/models/status?refresh=true").json()["roles"]["writer"]["status"] == (
        "auth_error"
    )


def test_the_event_stream_follows_a_turn(services, base_state):
    gid = saved_game(services.storage.games, base_state)
    models = services.models.get()

    async def scenario():
        events = games_api.game_events(gid, services, models)
        nxt = lambda: asyncio.wait_for(anext(events), 5)  # noqa: E731 - a local shorthand
        first = await nxt()
        assert first.full and first.world is not None and first.base is not None
        assert [e.text for e in first.entries] == ["the opening"]

        services.games.take_turn(gid, "hello")
        seen = [await nxt()]
        while seen[-1].busy:
            seen.append(await nxt())
        assert not any(v.full or v.base for v in seen)
        assert [e.text for v in seen for e in v.entries] == ["hello", "outcome 0"]
        worlds = [v.world for v in seen if v.world is not None]
        assert worlds and worlds[-1].turn == 1  # sent with the change, not again after it

        game = services.games.get(gid)
        transcript.touch(
            game, game.transcript[-1]
        )  # as while prose streams in: the world is unchanged
        quiet = await nxt()
        assert quiet.world is None and [e.text for e in quiet.entries] == ["outcome 0"]

        services.games.undo(gid)  # a replaced state: everything again
        again = await nxt()
        assert again.full and again.world is not None and again.world.turn == 0
        assert [e.text for e in again.entries] == ["the opening"]
        services.games.close()  # the server stops: so does the stream
        with pytest.raises(StopAsyncIteration):
            await nxt()

    asyncio.run(scenario())


def test_the_event_stream_of_an_unknown_game_is_a_404(client):
    assert client.get("/api/games/20200101-000000-dead/events").status_code == 404


def test_step_calls_come_on_their_own(client, services, base_state):
    game = story.new_game(base_state, "")
    calls = [LLMCall(stage="validate", label="check", messages=[{"role": "user", "content": "x"}])]
    step = transcript.add(game, EntryKind.STEP, step=StepInfo(name="validate", calls=calls))
    services.storage.games.save(game)
    g = client.get(f"/api/games/{game.game_id}").json()
    row = next(e["step"] for e in g["entries"] if e["kind"] == "step")
    assert row["call_count"] == 1 and "calls" not in row
    got = client.get(f"/api/games/{game.game_id}/entries/{step.id}/calls").json()
    assert [c["messages"] for c in got] == [[{"role": "user", "content": "x"}]]
    assert client.get(f"/api/games/{game.game_id}/entries/99/calls").status_code == 404
    services.games._games.pop(
        game.game_id
    )  # read it again, as after a restart: the calls from the trace file
    g = client.get(f"/api/games/{game.game_id}").json()
    assert next(e["step"] for e in g["entries"] if e["kind"] == "step")["call_count"] == 1
    got = client.get(f"/api/games/{game.game_id}/entries/{step.id}/calls").json()
    assert [c["messages"] for c in got] == [[{"role": "user", "content": "x"}]]


def test_a_step_record_read_from_a_save_comes_on_its_own(client, services, base_state):
    """TASK-066: the view of a step read from a save leaves its record out; it comes from .../data."""
    game = story.new_game(base_state, "")
    step = transcript.add(game, EntryKind.STEP, step=StepInfo(name="validate", status="done"))
    step.step.data = {"warnings": ["a warning"]}  # pyrefly: ignore[missing-attribute]
    services.storage.games.save(game)
    g = client.get(f"/api/games/{game.game_id}").json()  # read from the save
    assert g["fork_turns"] == [0]
    assert next(e["step"] for e in g["entries"] if e["kind"] == "step")["data"] is None
    got = client.get(f"/api/games/{game.game_id}/entries/{step.id}/data").json()
    assert got == {"data": {"kind": "validate", "warnings": ["a warning"]}}
    assert client.get(f"/api/games/{game.game_id}/entries/99/data").status_code == 404


def test_the_chapter_choice_ends_the_story_or_plans_the_next_chapter(
    client, services, base_state, monkeypatch
):
    async def fake_end(game, ctx):
        game.turn += 1
        transcript.add(game, EntryKind.CHAPTER, text="Epilogue")
        game.arc_state = ArcState.ENDED

    async def fake_continue(game, ctx):
        game.turn += 1
        transcript.add(game, EntryKind.CHAPTER, text=f"Chapter {game.chapter + 1}")
        game.chapter, game.arc_state = game.chapter + 1, ArcState.ACTIVE

    monkeypatch.setattr(sessions, "end_story", fake_end)
    monkeypatch.setattr(sessions, "continue_story", fake_continue)
    gid = saved_game(services.storage.games, base_state)
    url = f"/api/games/{gid}/chapter"
    r = client.post(url, json={"choice": "end"})
    assert r.status_code == 409 and r.json() == {"detail": "the chapter has not ended"}

    game = services.games.get(gid)
    game.arc_state = ArcState.FINALE  # its climax still open: nothing is offered
    assert client.post(url, json={"choice": "end"}).status_code == 409
    # the climax is settled and the scene plays on: the chapter's end is offered, and the player takes it
    game.finale_staged, game.climax_resolved_turn = True, 1
    assert client.post(url, json={"choice": "later"}).status_code == 422
    assert client.post(url, json={"choice": "continue"}).status_code == 202
    g = wait(client, gid)
    chapters = [e["text"] for e in g["entries"] if e["kind"] == "chapter"]
    assert chapters == ["Chapter 2"] and g["world"]["arc_state"] == "active"
    assert g["world"]["last_action"] == {"kind": "chapter", "text": "", "choice": "continue"}

    # undo returns to the choice; ending instead writes the epilogue
    assert client.post(f"/api/games/{gid}/undo").json() == {"turn": 0}
    assert client.post(url, json={"choice": "end"}).status_code == 202
    g = wait(client, gid)
    assert [e["text"] for e in g["entries"] if e["kind"] == "chapter"] == ["Epilogue"]
    assert g["world"]["arc_state"] == "ended"
    assert client.post(url, json={"choice": "continue"}).status_code == 409


# --- player portraits -------------------------------------------------------------------------------------------

PNG = b"\x89PNG\r\n\x1a\n" + b"png pixels"
JPEG = b"\xff\xd8\xff\xe0" + b"jpeg pixels"


def test_a_saved_player_has_an_optional_portrait(client, services):
    client.put("/api/players/kael", json=PlayerProfile(name="Kael").model_dump())
    assert client.get("/api/players").json()[0]["portrait"] is False
    assert client.get("/api/players/kael/portrait").status_code == 404

    assert client.put("/api/players/kael/portrait", content=PNG).status_code == 200
    got = client.get("/api/players/kael/portrait")
    assert got.content == PNG and got.headers["content-type"] == "image/png"
    assert client.get("/api/players").json()[0]["portrait"] is True

    # a new image replaces the old one, even of another type; the type comes from the bytes
    client.put("/api/players/kael/portrait", content=JPEG, headers={"content-type": "image/png"})
    assert client.get("/api/players/kael/portrait").headers["content-type"] == "image/jpeg"
    assert [p.name for p in services.paths.players.glob("kael.*")] == ["kael.jpg", "kael.json"]

    assert client.put("/api/players/kael/portrait", content=b"not an image").status_code == 400
    assert client.put("/api/players/nobody/portrait", content=PNG).status_code == 404
    assert client.delete("/api/players/kael/portrait").status_code == 200
    assert client.delete("/api/players/kael/portrait").status_code == 404

    client.put("/api/players/kael/portrait", content=PNG)
    client.delete("/api/players/kael")
    assert not list(
        services.paths.players.glob("kael.*")
    )  # deleting the player deletes the portrait


def test_the_portrait_goes_with_the_player_into_runs_games_and_forks(
    client, services, base_state, monkeypatch
):
    services.cards.cards = {
        "a": NormalizedCard(card_id="a", name="a", source_file="a.png", spec="v2")
    }

    async def fake_ingest(cards, states, llm, *, force_refresh, run, cache):
        for s in states.values():
            run.save_state(s)

    services.jobs.runner = fake_ingest
    kael = PlayerProfile(name="Kael").model_dump()
    client.put("/api/players/kael", json=kael)
    client.put("/api/players/kael/portrait", content=PNG)

    body = {"player": kael, "card_ids": ["a"], "player_slug": "kael"}
    run_id = client.post("/api/ingest", json=body).json()["run_id"]
    run = services.storage.runs.get(run_id)
    assert run.portrait() is not None and run.portrait().read_bytes() == PNG
    # ingesting into the same run again without the portrait takes it away from the run
    client.post("/api/ingest", json={"player": kael, "card_ids": ["a"], "run_id": run_id})
    assert run.portrait() is None
    assert client.post("/api/ingest", json=body | {"player_slug": "nobody"}).status_code == 400

    async def fake_start(game, models, card=None):
        transcript.add(game, EntryKind.PROSE, text="the opening")

    monkeypatch.setattr(sessions, "start_game", fake_start)
    ingested_run(services, base_state)
    services.storage.runs.get("run1").set_portrait(services.paths.players / "kael.png")
    gid = client.post("/api/games", json={"run_id": "run1", "card_id": "test-card"}).json()[
        "game_id"
    ]
    g = wait(client, gid)
    assert g["player_portrait"] is True
    assert client.get(f"/api/games/{gid}/portrait").content == PNG

    # the game keeps the portrait its player had when it started
    client.put("/api/players/kael/portrait", content=JPEG)
    assert client.get(f"/api/games/{gid}/portrait").content == PNG

    fid = client.post(f"/api/games/{gid}/fork", json={}).json()["game_id"]
    assert client.get(f"/api/games/{fid}/portrait").content == PNG

    services.storage.runs.get("run1").set_portrait(None)
    plain = client.post("/api/games", json={"run_id": "run1", "card_id": "test-card"}).json()
    assert wait(client, plain["game_id"])["player_portrait"] is False
    assert client.get(f"/api/games/{plain['game_id']}/portrait").status_code == 404


def test_a_gauge_is_edited_through_the_api_and_undo_and_forks_cut_its_log(
    client, services, base_state
):
    """TASK-036: the player's edit goes through the one write path and is recorded; the state before a turn, which
    undo and forks restore, keeps the log as it stood then."""
    from agentic_tavern.game import gauges as G
    from agentic_tavern.models import CardAnalysis, CardGauge, CardGauges

    base_state.analysis = CardAnalysis(
        gauges=CardGauges(gauges=[CardGauge(label="O₂", unit="%", start=100)])
    )
    gid = saved_game(services.storage.games, base_state)
    r = client.post(f"/api/games/{gid}/gauges/o2", json={"value": 80, "note": "a leak"})
    assert r.status_code == 200 and r.json() == {"change": "O₂ set to 80%"}
    g = play(client, gid, "one")
    assert any(e["text"] == "Gauge: O₂ set to 80% (a leak)" for e in g["entries"])
    client.post(f"/api/games/{gid}/gauges/o2", json={"value": 20})
    play(client, gid, "two")
    assert client.post(f"/api/games/{gid}/gauges/fuel", json={"value": 1}).status_code == 404

    def o2(game_id):
        return G.value(services.storage.games.load(game_id), "o2")

    assert o2(gid) == 20
    fork_at_0 = client.post(f"/api/games/{gid}/fork", json={"turn": 0}).json()["game_id"]
    assert o2(fork_at_0) == 80  # the edit after turn 1 is not in the state from before it
    assert client.post(f"/api/games/{gid}/undo").json() == {"turn": 1}
    assert o2(gid) == 20  # made before turn 2's snapshot
    client.post(f"/api/games/{gid}/undo")
    assert o2(gid) == 80


def test_a_game_s_token_usage_is_totalled_per_stage_and_per_model(client, services, base_state):
    """TASK-050: every attempt counts, failed ones too; replayed calls apart; the same from memory and from disk."""
    game = story.new_game(base_state, "")
    local, cloud = (
        {"model": "gem", "host": "127.0.0.1:8080"},
        {"model": "flash", "host": "cloud.test"},
    )
    turn = [
        LLMCall(
            stage="interpreter",
            **local,
            prompt_tokens=100,
            completion_tokens=10,
            latency_s=1.0,
            ok=False,
        ),
        LLMCall(
            stage="interpreter",
            **local,
            attempt=2,
            prompt_tokens=120,
            completion_tokens=12,
            ok=True,
        ),
        LLMCall(
            stage="director",
            **cloud,
            prompt_tokens=1000,
            cached_tokens=800,
            completion_tokens=300,
            reasoning_tokens=200,
            reasoning_estimated=True,
            latency_s=4.5,
            ok=True,
            messages=[{"role": "user", "content": "big"}],
        ),
        LLMCall(stage="writer", **local, ok=True),  # no usage reported
    ]
    transcript.add(game, EntryKind.STEP, step=StepInfo(name="turn", calls=turn))
    replayed = [LLMCall(stage="director", **cloud, prompt_tokens=999, replayed=True, ok=True)]
    transcript.add(game, EntryKind.STEP, step=StepInfo(name="fork", calls=replayed))
    services.storage.games.save(game)

    def usage() -> dict:
        return client.get(f"/api/games/{game.game_id}/usage").json()

    first = usage()
    services.games._games.pop(game.game_id)  # read again from the trace files
    got = usage()
    assert got == first
    total = got["total"]
    assert (total["calls"], total["failed"], total["unreported"]) == (4, 1, 1)
    assert (total["prompt_tokens"], total["cached_tokens"], total["completion_tokens"]) == (
        1220,
        800,
        322,
    )
    assert (total["reasoning_tokens"], total["reasoning_estimated"], total["latency_s"]) == (
        200,
        1,
        5.5,
    )
    assert got["replayed"] == 1
    assert [(r["key"], r["calls"], r["prompt_tokens"], r["models"]) for r in got["stages"]] == [
        ("interpreter", 2, 220, ["gem @ 127.0.0.1:8080"]),
        ("director", 1, 1000, ["flash @ cloud.test"]),
        ("writer", 1, 0, ["gem @ 127.0.0.1:8080"]),
    ]
    assert [(r["key"], r["calls"], r["models"]) for r in got["models"]] == [
        ("gem @ 127.0.0.1:8080", 3, ["interpreter", "writer"]),
        ("flash @ cloud.test", 1, ["director"]),
    ]
    assert client.get("/api/games/20200101-000000-dead/usage").status_code == 404


# --- undo, swipes and forks cut the log (through the API) ---------------------------------------------------------


def lane_turns(monkeypatch):
    """A turn that closes a scene and queues it; a lane that writes one memory per queued scene, after a pause."""
    from agentic_tavern.game import record_lane
    from agentic_tavern.game.state import MemoryRecord

    async def fake_turn(game, text, ctx):
        game.turn += 1
        transcript.add(game, EntryKind.PLAYER, text=text)
        transcript.add(game, EntryKind.PROSE, text=f"prose {game.turn}")
        game.record_due.append(game.scene_index)
        game.scene_index += 1

    async def fake_lane(game, ctx):
        while game.record_due:
            await asyncio.sleep(0.05)
            s = game.record_due.pop(0)
            game.memories.append(
                MemoryRecord(
                    id=f"M{s}.lucy.1",
                    character_id="lucy",
                    scene=s,
                    turn=game.turn,
                    text=f"scene {s}",
                )
            )
            game.touch()

    monkeypatch.setattr(sessions, "run_turn", fake_turn)
    monkeypatch.setattr(record_lane, "run_pending", fake_lane)


def mems(services, gid) -> list[str]:
    return [m.text for m in services.storage.games.load(gid).memories]


def settle(services, gid, n):
    import time

    for _ in range(200):
        if len(mems(services, gid)) >= n:
            return
        time.sleep(0.01)
    raise AssertionError("the lane did not finish")


def test_the_next_turn_waits_for_the_lane_and_undo_cuts_its_log(
    client, services, base_state, monkeypatch
):
    lane_turns(monkeypatch)
    gid = saved_game(services.storage.games, base_state)
    play(client, gid, "one")
    play(client, gid, "two")  # its snapshot is taken after the first lane finished
    settle(services, gid, 2)
    assert mems(services, gid) == ["scene 0", "scene 1"]
    assert client.post(f"/api/games/{gid}/undo").json() == {"turn": 1}
    assert mems(services, gid) == ["scene 0"]


def test_a_reroll_and_a_fork_cut_the_log(client, services, base_state, monkeypatch):
    lane_turns(monkeypatch)
    gid = saved_game(services.storage.games, base_state)
    play(client, gid, "one")
    play(client, gid, "two")
    settle(services, gid, 2)
    fork = client.post(f"/api/games/{gid}/fork", json={"turn": 1}).json()["game_id"]
    assert mems(services, fork) == ["scene 0"]
    assert client.post(f"/api/games/{gid}/reroll").status_code == 202
    settle(services, gid, 2)
    assert mems(services, gid) == [
        "scene 0",
        "scene 1",
    ]  # the rerun turn's lane, not the old one's as well


def test_an_undo_while_the_lane_runs_cancels_it(client, services, base_state, monkeypatch):
    lane_turns(monkeypatch)
    gid = saved_game(services.storage.games, base_state)
    play(client, gid, "one")
    settle(services, gid, 1)
    play(client, gid, "two")
    client.post(f"/api/games/{gid}/undo")  # the lane of turn two is still sleeping
    import time

    time.sleep(0.15)
    assert mems(services, gid) == ["scene 0"]
    assert services.storage.games.load(gid).turn == 1


def fact_turns(monkeypatch):
    """TASK-056: a turn that queues its facts; a lane that writes one fact per queued turn, after a pause."""
    from agentic_tavern.game import record_lane
    from agentic_tavern.game.state import FactRecord

    async def fake_turn(game, text, ctx):
        game.turn += 1
        transcript.add(game, EntryKind.PLAYER, text=text)
        transcript.add(game, EntryKind.PROSE, text=f"prose {game.turn}")
        game.facts_due.append(game.turn)

    runs = iter(range(1, 100))

    async def fake_lane(game, ctx):
        while game.facts_due:
            await asyncio.sleep(0.05)
            t = game.facts_due.pop(0)
            value = f"turn {t}, run {next(runs)}"  # a rerun of a turn writes another fact
            game.facts.append(
                FactRecord(id=f"F{t}.1", predicate="other", value=value, event_id=f"T{t}.1")
            )
            game.touch()

    monkeypatch.setattr(sessions, "run_turn", fake_turn)
    monkeypatch.setattr(record_lane, "run_pending", fake_lane)


def facts_of(services, gid) -> list[str]:
    return [f.value for f in services.storage.games.load(gid).facts]


def settle_facts(services, gid, n):
    import time

    for _ in range(200):
        if len(facts_of(services, gid)) >= n:
            return
        time.sleep(0.01)
    raise AssertionError("the lane did not finish")


def test_undo_cuts_the_fact_log(client, services, base_state, monkeypatch):
    fact_turns(monkeypatch)
    gid = saved_game(services.storage.games, base_state)
    play(client, gid, "one")
    play(client, gid, "two")
    settle_facts(services, gid, 2)
    assert client.post(f"/api/games/{gid}/undo").json() == {"turn": 1}
    assert facts_of(services, gid) == ["turn 1, run 1"]


def test_a_swipe_cuts_the_fact_log(client, services, base_state, monkeypatch):
    import time

    fact_turns(monkeypatch)
    gid = saved_game(services.storage.games, base_state)
    play(client, gid, "one")
    play(client, gid, "two")
    settle_facts(services, gid, 2)
    assert client.post(f"/api/games/{gid}/reroll").status_code == 202
    for _ in range(200):  # the rerun turn's facts, in place of the old ones
        if facts_of(services, gid)[-1:] == ["turn 2, run 3"]:
            break
        time.sleep(0.01)
    assert facts_of(services, gid) == ["turn 1, run 1", "turn 2, run 3"]
    assert client.post(f"/api/games/{gid}/swipe", json={"index": 0}).status_code == 200
    assert facts_of(services, gid) == ["turn 1, run 1", "turn 2, run 2"]


def test_a_fork_cuts_the_fact_log(client, services, base_state, monkeypatch):
    fact_turns(monkeypatch)
    gid = saved_game(services.storage.games, base_state)
    play(client, gid, "one")
    play(client, gid, "two")
    settle_facts(services, gid, 2)
    fork = client.post(f"/api/games/{gid}/fork", json={"turn": 1}).json()["game_id"]
    assert facts_of(services, fork) == ["turn 1, run 1"]
    got = client.get(f"/api/games/{fork}/facts").json()
    assert [v["fact"]["value"] for v in got["now"]] == ["turn 1, run 1"] and got["outdated"] == []


def test_a_turn_sent_while_the_lane_runs_makes_its_first_calls_ahead(
    client, services, base_state, monkeypatch
):
    """TASK-084: with the lane of turn one still running, turn two's first stages run ahead on a copy (with a
    speculation recording) and the real turn runs after the lane with the same speculation serving; with the lane
    done, nothing runs ahead."""
    from agentic_tavern.game import record_lane
    from agentic_tavern.game.state import MemoryRecord
    from agentic_tavern.llm import speculation as S

    lane_turns(monkeypatch)

    async def slow_lane(game, ctx):  # long enough that turn two always arrives while it runs
        while game.record_due:
            await asyncio.sleep(1.0)
            s = game.record_due.pop(0)
            game.memories.append(
                MemoryRecord(
                    id=f"M{s}.lucy.1",
                    character_id="lucy",
                    scene=s,
                    turn=game.turn,
                    text=f"scene {s}",
                )
            )
            game.touch()

    monkeypatch.setattr(record_lane, "run_pending", slow_lane)
    seen: list[tuple[str, object, int]] = []
    real_turn = sessions.run_turn  # lane_turns' fake

    async def fake_ahead(game, text, ctx):
        seen.append(("ahead", S.recording(), game.turn))
        game.turn += 1  # the copy's own change, never the live game's

    async def turn(game, text, ctx):
        seen.append(("turn", S.serving(), len(mems_now(game))))
        await real_turn(game, text, ctx)

    def mems_now(game):
        return [m.text for m in game.memories]

    monkeypatch.setattr(sessions, "speculate", fake_ahead)
    monkeypatch.setattr(sessions, "run_turn", turn)
    gid = saved_game(services.storage.games, base_state)
    play(client, gid, "one")  # no lane yet: nothing ahead
    assert (
        client.post(f"/api/games/{gid}/turn", json={"text": "two"}).status_code == 202
    )  # the lane sleeps: ahead
    for _ in range(500):
        if len(mems(services, gid)) >= 2:
            break
        time.sleep(0.01)
    kinds = [k for k, _, _ in seen]
    assert kinds == ["turn", "ahead", "turn"]
    assert seen[0][1] is None
    ahead, real = seen[1], seen[2]
    assert isinstance(ahead[1], S.Speculation) and real[1] is ahead[1]
    assert ahead[2] == 1  # the copy starts where the live game is
    assert real[2] == 1  # the real turn ran after the lane: turn one's memory is in
    assert services.storage.games.load(gid).turn == 2  # the copy's change never reached the game
