"""TASK-104.1 and TASK-104.2: a card prepared for a game in two cached steps, games started from it, and long actions
cancelled (a turn, a reroll, a preparation)."""

import asyncio
import time
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING, cast

import pytest
from fastapi.testclient import TestClient

from agentic_tavern import ingest
from agentic_tavern.api.app import create_app
from agentic_tavern.api.deps import Services
from agentic_tavern.cards import CardLibrary, NormalizedCard
from agentic_tavern.game import sessions, transcript
from agentic_tavern.game.enums import EntryKind
from agentic_tavern.models import (
    CardAnalysis,
    CardCalendar,
    CardGauges,
    CardLayout,
    CharacterExtraction,
    DirectorPlan,
    IngestStage,
    IngestStatus,
    PlayerIntegration,
    PlayerProfile,
)
from agentic_tavern.settings import Paths
from agentic_tavern.storage import CardCache, PreparedCache
from agentic_tavern.storage.prepared import player_key
from tests.fakes import FakeLLM, model_info

if TYPE_CHECKING:
    from agentic_tavern.llm.client import LLMClient
    from agentic_tavern.llm.models import Models

CARD = NormalizedCard(
    card_id="lucy-0123456789",
    source_file="lucy.png",
    spec="v2",
    name="Lucy",
    description="A netrunner.",
    first_mes="The bar is loud.",
    alternate_greetings=["The roof is quiet."],
)
KAEL = PlayerProfile(name="Kael", background="A courier.")


def step1() -> dict[str, list]:
    return {
        "analyze": [CardAnalysis(), CardCalendar(), CardLayout(), CardGauges()],
        "characters": [CharacterExtraction(name="Lucy", summary="s", traits=["t"], backstory="b")],
    }


def step2() -> dict[str, list]:
    return {"player": [PlayerIntegration(in_world_role="a courier")], "director": [DirectorPlan()]}


def prepare(llm: FakeLLM, root: Path, player: PlayerProfile = KAEL, greeting: int = 0, **kw):
    state = ingest.new_session(CARD, player, "", greeting)
    return asyncio.run(
        ingest.prepare_card(
            state,
            CARD,
            cast("LLMClient", llm),
            cache=CardCache(root / "cache", "v"),
            prepared=PreparedCache(root / "cache" / "prepared", "v"),
            **kw,
        )
    )


def test_each_step_is_run_once_and_then_taken_from_its_cache(tmp_path):
    llm = FakeLLM(step1() | step2())
    first = prepare(llm, tmp_path)
    assert not first.error and first.arc is not None
    assert llm.calls == [
        "card analysis",
        "card calendar",
        "card layout",
        "card gauges",
        "character: Lucy",
        "player integration",
        "director plan",
    ]

    llm.calls.clear()
    again = prepare(llm, tmp_path)  # the same card, player and opening: no call at all
    assert llm.calls == []
    assert {s.status for s in again.stages.values()} == {IngestStatus.CACHED}
    assert again.player_integration == first.player_integration
    assert all(c.cached for c in again.trace)

    llm.outputs = step2()
    edited = prepare(llm, tmp_path, PlayerProfile(name="Kael", background="A smuggler."))
    assert llm.calls == ["player integration", "director plan"]  # step 1 from its cache
    assert edited.stages[IngestStage.ANALYZE].status == IngestStatus.CACHED

    llm.calls.clear()
    llm.outputs = step2()
    roof = prepare(llm, tmp_path, greeting=1)  # another opening is another step 2
    assert llm.calls == ["player integration", "director plan"] and roof.greeting == 1

    # a new portrait or whitespace is not a new player; the opening must exist
    assert player_key(KAEL) == player_key(PlayerProfile(name=" Kael ", background="A courier."))
    assert "no opening 2" in (prepare(llm, tmp_path, greeting=2).error or "")


def test_a_preparation_s_calls_carry_a_session(tmp_path):
    """opencode go refuses a call without a session header (found in the cloud check): a preparation has no run, so
    its calls take a session of the card, the player and the opening."""
    sessions_seen = []

    class Recording(FakeLLM):
        async def structured(self, **kw):
            sessions_seen.append(kw.get("session"))
            return await super().structured(**kw)

    prepare(Recording(step1() | step2()), tmp_path)
    assert len(sessions_seen) == 7
    assert set(sessions_seen) == {f"prep-{CARD.card_id}-{player_key(KAEL)}-0"}


def test_a_failed_preparation_is_not_kept(tmp_path):
    llm = FakeLLM(step1() | {"player": []})  # the player call fails (no answer queued)
    state = prepare(llm, tmp_path)
    assert state.error and state.stages[IngestStage.DIRECTOR].status == IngestStatus.SKIPPED
    assert PreparedCache(tmp_path / "cache" / "prepared", "v").list(CARD.card_id) == []
    # step 1 was kept: a second try runs step 2 only
    llm.calls.clear()
    llm.outputs = step2()
    assert not prepare(llm, tmp_path).error
    assert llm.calls == ["player integration", "director plan"]


# --- through the API ------------------------------------------------------------------------------------------------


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

    llm = FakeLLM(step1() | step2())
    described = {"planner": model_info("m"), "writer": model_info("m"), "single_model": True}
    fake_models = SimpleNamespace(
        describe=lambda: described, detect_context=detect_context, planner=llm
    )

    async def fake_start(game, models, card=None):
        transcript.add(game, EntryKind.PROSE, text=f"opening {game.greeting}")

    monkeypatch.setattr(sessions, "start_game", fake_start)
    s = Services.under(
        Paths.under(tmp_path), models=cast("Models", fake_models), cards=FakeCards([CARD])
    )
    s.storage.players.save("kael", KAEL)
    return s


@pytest.fixture
def client(services):
    with TestClient(create_app(services)) as c:
        yield c


def until(check, what: str):
    for _ in range(300):
        if (got := check()) is not None:
            return got
        time.sleep(0.01)
    raise AssertionError(f"{what} did not happen")


def job_done(client, job_id):
    return until(
        lambda: (j := client.get(f"/api/jobs/{job_id}").json()) and (j if j["done"] else None),
        "the job",
    )


def idle(client, gid):
    return until(
        lambda: (g := client.get(f"/api/games/{gid}").json()) and (None if g["busy"] else g),
        "the action",
    )


def test_a_game_starts_from_the_card_prepared_for_the_player(client, services):
    body = {"card_id": CARD.card_id, "player": "kael", "greeting": 1}
    assert client.post("/api/games", json=body).status_code == 409  # not prepared yet
    assert client.post("/api/prepare", json=body | {"player": "nobody"}).status_code == 404
    assert client.post("/api/prepare", json=body | {"greeting": 5}).status_code == 400

    services.models.get().planner.outputs = step1() | step2()
    job = job_done(client, client.post("/api/prepare", json=body).json()["job_id"])
    assert not job["error"] and job["states"][0]["greeting"] == 1
    assert client.get(f"/api/cards/{CARD.card_id}/analysis").json()["characters"][0]["name"] == (
        "Lucy"
    )
    [entry] = client.get(f"/api/cards/{CARD.card_id}/prepared").json()
    assert entry["player_name"] == "Kael" and entry["greeting"] == 1 and entry["ok"]
    one = client.get(f"/api/cards/{CARD.card_id}/prepared/{entry['player_key']}/1").json()
    assert one["player_integration"]["in_world_role"] == "a courier"

    again = client.post("/api/prepare", json=body).json()  # cached: done at once, no model call
    assert job_done(client, again["job_id"])["states"][0]["stages"]["player"]["status"] == "cached"

    gid = client.post("/api/games", json=body).json()["game_id"]
    g = idle(client, gid)
    assert [e["text"] for e in g["entries"] if e["kind"] == "prose"] == ["opening 1"]
    assert g["world"]["player"]["name"] == "Kael" and g["world"]["greeting"] == 1


def test_a_preparation_is_cancelled_and_not_kept(client, services, monkeypatch):
    started = asyncio.Event()

    async def blocked(state, card, llm, **kw):
        try:
            started.set()
            await asyncio.sleep(60)
        except asyncio.CancelledError as exc:
            ingest._failed(state, exc)
            raise

    services.jobs.preparer = blocked
    body = {"card_id": CARD.card_id, "player": "kael"}
    first = client.post("/api/prepare", json=body).json()
    assert client.post("/api/prepare", json=body).json()["job_id"] == first["job_id"]  # joined
    r = client.post(f"/api/jobs/{first['job_id']}/cancel")
    assert r.status_code == 200
    job = job_done(client, first["job_id"])
    assert job["cancelled"] and job["error"] == "cancelled"
    assert job["states"][0]["error"] == "cancelled"
    assert client.post(f"/api/jobs/{first['job_id']}/cancel").status_code == 409
    assert client.get(f"/api/cards/{CARD.card_id}/prepared").json() == []


# --- cancelling a game's action -------------------------------------------------------------------------------------


def test_a_cancelled_turn_leaves_the_game_as_it_was(client, services, monkeypatch, base_state):
    from agentic_tavern.game import story

    game = story.new_game(base_state, "")
    transcript.add(game, EntryKind.NARRATION, text="the opening")
    services.storage.games.save(game)
    gid = game.game_id
    closed = []

    async def turn(game, text, ctx):
        game.turn += 1
        transcript.add(game, EntryKind.PLAYER, text=text)
        if text == "wait":
            try:
                await asyncio.sleep(60)  # a model call in flight
            except asyncio.CancelledError:
                closed.append(text)
                raise
        transcript.add(game, EntryKind.PROSE, text=f"after {text}")

    monkeypatch.setattr(sessions, "run_turn", turn)
    assert client.post(f"/api/games/{gid}/cancel").status_code == 409  # nothing running
    assert client.post(f"/api/games/{gid}/turn", json={"text": "hello"}).status_code == 202
    before = idle(client, gid)
    assert client.post(f"/api/games/{gid}/turn", json={"text": "wait"}).status_code == 202
    until(
        lambda: (
            True
            if any(e["text"] == "wait" for e in client.get(f"/api/games/{gid}").json()["entries"])
            else None
        ),
        "the turn's start",
    )
    assert client.post(f"/api/games/{gid}/cancel").status_code == 202
    after = idle(client, gid)
    assert closed == ["wait"]
    assert after["world"]["turn"] == before["world"]["turn"] == 1
    story_of = lambda g: [(e["kind"], e["text"]) for e in g["entries"] if e["kind"] != "system"]  # noqa: E731
    assert story_of(after) == story_of(before)
    assert any(e["text"] == "Cancelled." for e in after["entries"] if e["kind"] == "system")
    # the undo stack is as before the cancelled turn: undo goes back before "hello"
    assert client.post(f"/api/games/{gid}/undo").json()["turn"] == 0
    # and the game plays on
    assert client.post(f"/api/games/{gid}/turn", json={"text": "again"}).status_code == 202
    assert [e["text"] for e in idle(client, gid)["entries"] if e["kind"] == "prose"][-1] == (
        "after again"
    )


def test_a_cancelled_reroll_goes_back_to_the_variant_it_left(
    client, services, monkeypatch, base_state
):
    from agentic_tavern.game import story

    game = story.new_game(base_state, "")
    transcript.add(game, EntryKind.NARRATION, text="the opening")
    services.storage.games.save(game)
    gid = game.game_id
    runs = iter(["first", "wait"])

    async def turn(game, text, ctx):
        game.turn += 1
        transcript.add(game, EntryKind.PLAYER, text=text)
        outcome = next(runs)
        if outcome == "wait":
            await asyncio.sleep(60)
        transcript.add(game, EntryKind.PROSE, text=outcome)

    monkeypatch.setattr(sessions, "run_turn", turn)
    client.post(f"/api/games/{gid}/turn", json={"text": "go"})
    idle(client, gid)
    assert client.post(f"/api/games/{gid}/reroll").status_code == 202
    time.sleep(0.05)
    assert client.post(f"/api/games/{gid}/cancel").status_code == 202
    g = idle(client, gid)
    assert [e["text"] for e in g["entries"] if e["kind"] == "prose"] == ["the opening", "first"]
    assert g["world"]["swipe_index"] == 0
