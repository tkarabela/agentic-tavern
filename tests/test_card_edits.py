"""TASK-117: what ingestion made of a card, edited on the card screen: step 1 (the analysis and the characters) and
step 2 (per player and opening), checked by ingestion's own checks on save, kept across prompt versions, and what
every new game is built on."""

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, cast

import pytest
from fastapi.testclient import TestClient

from agentic_tavern import ingest
from agentic_tavern.api.app import create_app
from agentic_tavern.api.deps import Services
from agentic_tavern.cards import CardLibrary, NormalizedCard
from agentic_tavern.game import story
from agentic_tavern.game.llm_schemas import (
    Adjudication,
    BeatCandidate,
    DirectorTurn,
    NarrationPlan,
    PlayerAction,
)
from agentic_tavern.game.turn import run_turn
from agentic_tavern.models import (
    CardAnalysis,
    CardCalendar,
    CardGauges,
    CardLayout,
    CharacterExtraction,
    DirectorArc,
    DirectorPlan,
    Goals,
    IngestStage,
    Milestone,
    NPCView,
    PlayerIntegration,
    PlayerProfile,
    SceneSnapshot,
    Thread,
    Voice,
)
from agentic_tavern.settings import Paths
from agentic_tavern.storage import CardCache, PreparedCache
from agentic_tavern.storage.prepared import player_key
from tests.fakes import FakeLLM, model_info, models, sheet

if TYPE_CHECKING:
    from agentic_tavern.llm.client import LLMClient
    from agentic_tavern.llm.models import Models

CARD = NormalizedCard(
    card_id="lucy-0123456789",
    source_file="lucy.png",
    spec="v2",
    name="Lucy",
    description="A netrunner. On Monday the bar opens. On Tuesday the bar burns.",
    first_mes="The bar is loud.",
)
KAEL = PlayerProfile(name="Kael", background="A courier.")
KEY = player_key(KAEL)


def step1() -> dict[str, list]:
    return {
        "analyze": [
            CardAnalysis(canon_facts=["The bar is called the Afterlife."]),
            CardCalendar(),
            CardLayout(),
            CardGauges(),
        ],
        "characters": [
            CharacterExtraction(
                name="Lucy",
                summary="A netrunner.",
                traits=["wary"],
                backstory="An orphan.",
                goals=Goals(immediate=["keep the shard"]),
                voice=Voice(sample_lines=["Took you long enough."]),
                secrets=["She sold the shard."],
            )
        ],
    }


def step2() -> dict[str, list]:
    return {
        "player": [
            PlayerIntegration(
                in_world_role="a courier",
                npc_views=[NPCView(character_id="lucy", stance="wary")],
                hooks=["A shard changes hands."],
            )
        ],
        "director": [
            DirectorPlan(
                threads=[Thread(id="t1", title="The shard", involved_character_ids=["lucy"])],
                opening_scene=SceneSnapshot(
                    location="Bar", present_character_ids=["lucy", "player"]
                ),
                arc=DirectorArc(
                    premise="p",
                    milestones=[
                        Milestone(id=f"m{i}", title=f"Step {i}", completion_condition="seen")
                        for i in (1, 2, 3)
                    ],
                ),
            )
        ],
    }


def prepare(llm: FakeLLM, root: Path, version: str = "v", **kw: Any):
    cache = CardCache(root / "cache", version)
    state = ingest.new_session(CARD, KAEL, "", 0)
    return asyncio.run(
        ingest.prepare_card(
            state,
            CARD,
            cast("LLMClient", llm),
            cache=cache,
            prepared=PreparedCache(root / "cache" / "prepared", version, step1=cache),
            **kw,
        )
    )


class FakeCards(CardLibrary):
    def __init__(self, cards):
        super().__init__(Path("unused"))
        self.cards = {c.card_id: c for c in cards}

    def load(self):
        return list(self.cards.values()), {}


@pytest.fixture
def services(tmp_path):
    llm = FakeLLM(step1() | step2())
    described = {"planner": model_info("m"), "writer": model_info("m"), "single_model": True}

    async def detect_context():
        return None

    fake_models = SimpleNamespace(
        describe=lambda: described, detect_context=detect_context, planner=llm
    )
    s = Services.under(
        Paths.under(tmp_path), models=cast("Models", fake_models), cards=FakeCards([CARD])
    )
    s.storage.players.save("kael", KAEL)
    # the card prepared for Kael: step 1 and step 2 in their caches
    state = ingest.new_session(CARD, KAEL, "", 0)
    asyncio.run(
        ingest.prepare_card(
            state, CARD, cast("LLMClient", llm), cache=s.storage.cache, prepared=s.storage.prepared
        )
    )
    assert not state.error
    return s


@pytest.fixture
def client(services):
    with TestClient(create_app(services)) as c:
        yield c


ANALYSIS = f"/api/cards/{CARD.card_id}/analysis"
PREPARED = f"/api/cards/{CARD.card_id}/prepared"
ONE = f"{PREPARED}/{KEY}/0"


def edited_step1(client) -> dict:
    view = client.get(ANALYSIS).json()
    body = {"analysis": view["analysis"], "characters": view["characters"]}
    body["analysis"]["canon_facts"].append("FACT-the-bar-is-a-front.")
    body["characters"][0]["secrets"] = ["SECRET-she-works-for-arasaka."]
    return body


# --- step 1 -----------------------------------------------------------------------------------------------------


def test_a_step_1_edit_is_saved_read_back_and_removes_the_card_s_step_2(client, services):
    view = client.get(ANALYSIS).json()
    assert view["edited"] is None and view["warnings"] == []
    assert len(client.get(PREPARED).json()) == 1

    r = client.put(ANALYSIS, json=edited_step1(client))
    assert r.status_code == 200, r.text
    assert r.json()["prepared_removed"] == 1
    assert client.get(PREPARED).json() == []  # built on the step 1 it replaced

    again = client.get(ANALYSIS).json()
    assert again["analysis"]["canon_facts"][-1] == "FACT-the-bar-is-a-front."
    assert again["characters"][0]["secrets"] == ["SECRET-she-works-for-arasaka."]
    assert again["edited"]["prompt_version"] == services.storage.cache.version
    assert again["edited"]["problem"] == ""
    # kept apart from ingestion's own entry
    original = services.storage.cache.load_original(CARD.card_id)
    assert original is not None and original[1][0].secrets == ["She sold the shard."]

    r = client.delete(f"{ANALYSIS}/edits")
    assert r.json() == {"discarded": True, "prepared_removed": 0}
    assert client.get(ANALYSIS).json()["characters"][0]["secrets"] == ["She sold the shard."]
    assert client.delete(f"{ANALYSIS}/edits").json()["discarded"] is False


def test_a_bad_step_1_edit_is_refused_with_its_problems_and_nothing_is_written(client, services):
    body = edited_step1(client)
    body["characters"].append(dict(body["characters"][0], name="Lucy's twin"))  # the same id
    body["characters"].append(dict(body["characters"][0], id="", name="Nobody"))
    body["analysis"]["calendar"] = {  # not the card's words: the calendar's own check
        "days": [
            {"name": "Monday", "events": [{"text": "On Monday the bar opens."}]},
            {"name": "Tuesday", "events": [{"text": "On Tuesday the bar is rebuilt."}]},
        ]
    }
    r = client.put(ANALYSIS, json=body)
    assert r.status_code == 400
    problems = r.json()["problems"]
    assert "Two characters have the id 'lucy'." in problems
    assert any("has no id" in p for p in problems)
    assert any(p.startswith("Calendar: event") and "rebuilt" in p for p in problems)
    assert r.json()["detail"].startswith("Not saved: 3 problems")
    # nothing written: no edit, the card's step 2 kept
    assert services.storage.cache.edits(CARD.card_id) is None
    assert client.get(ANALYSIS).json()["characters"][0]["secrets"] == ["She sold the shard."]
    assert len(client.get(PREPARED).json()) == 1

    # the card's own words are a calendar the check takes
    body = edited_step1(client)
    body["analysis"]["calendar"]["days"] = [
        {"name": "Monday", "events": [{"text": "On Monday the bar opens."}]},
        {"name": "Tuesday", "events": [{"text": "On Tuesday the bar burns."}]},
    ]
    assert client.put(ANALYSIS, json=body).status_code == 200
    # a record that does not read as the model: refused before any check
    body["characters"][0]["role"] = "boss"
    assert client.put(ANALYSIS, json=body).status_code == 422


def test_a_problem_the_step_already_had_is_a_warning_not_a_refusal(client, services):
    """Ingestion keeps a record without voice lines (a warning): an edit of something else is not refused for it."""
    analysis, characters, trace = services.storage.cache.load_original(CARD.card_id) or ((), [], [])
    characters[0].voice.sample_lines = []
    services.storage.cache.save(CARD.card_id, cast("CardAnalysis", analysis), characters, trace)
    assert client.get(ANALYSIS).json()["warnings"] == [
        "Character 'Lucy' has no voice sample lines."
    ]
    r = client.put(ANALYSIS, json=edited_step1(client))
    assert r.status_code == 200
    assert r.json()["analysis"]["warnings"] == ["Character 'Lucy' has no voice sample lines."]
    body = edited_step1(client)
    body["characters"][0]["goals"] = {"immediate": [], "long_term": []}  # a problem it brings
    r = client.put(ANALYSIS, json=body)
    assert r.status_code == 400 and r.json()["problems"] == ["Character 'Lucy' has no goals."]


def test_an_edited_step_1_is_kept_across_a_prompt_version(tmp_path):
    llm = FakeLLM(step1() | step2())
    prepare(llm, tmp_path)
    old = CardCache(tmp_path / "cache", "v")
    analysis, characters, trace = old.load(CARD.card_id) or pytest.fail("not cached")
    characters[0].secrets = ["SECRET-edited."]
    old.save_edited(CARD.card_id, analysis, characters, trace)

    new = CardCache(tmp_path / "cache", "v2")
    assert new.load_original(CARD.card_id) is None  # ingestion's entry is unreachable
    loaded = new.load(CARD.card_id)
    assert loaded is not None and loaded[1][0].secrets == ["SECRET-edited."]
    edits = new.edits(CARD.card_id)
    assert edits is not None and edits["prompt_version"] == "v" and edits["problem"] == ""

    # a preparation under the new version runs step 2 only, on the edited step 1
    llm.calls.clear()
    llm.outputs = step2()
    state = prepare(llm, tmp_path, "v2")
    assert llm.calls == ["player integration", "director plan"]
    assert state.characters[0].secrets == ["SECRET-edited."]
    assert state.stages[IngestStage.ANALYZE].detail == "edited on the card screen"
    # force_refresh runs again what the models made, not the edit
    llm.calls.clear()
    llm.outputs = step2()
    assert prepare(llm, tmp_path, "v2", force_refresh=True).characters[0].secrets == [
        "SECRET-edited."
    ]
    assert llm.calls == ["player integration", "director plan"]


def test_an_edit_that_no_longer_reads_is_reported_and_ingestion_s_step_1_used(client, services):
    assert client.put(ANALYSIS, json=edited_step1(client)).status_code == 200
    path = services.storage.cache.root / f"{CARD.card_id}.edited.json"
    raw = json.loads(path.read_text(encoding="utf-8"))
    raw["characters"][0]["role"] = "boss"  # a model change made it unreadable
    path.write_bytes(json.dumps(raw).encode())
    view = client.get(ANALYSIS).json()
    assert view["characters"][0]["secrets"] == ["She sold the shard."]
    assert "role" in view["edited"]["problem"]


def test_a_preparation_after_a_step_1_edit_carries_the_edited_text(client, services):
    """The new step 2 is planned on the edited step 1: the director's prompt has the edited secret and fact."""
    assert client.put(ANALYSIS, json=edited_step1(client)).status_code == 200
    llm = services.models.get().planner
    llm.outputs = step2()
    llm.calls.clear()
    state = ingest.new_session(CARD, KAEL, "", 0)
    asyncio.run(
        ingest.prepare_card(
            state, CARD, llm, cache=services.storage.cache, prepared=services.storage.prepared
        )
    )
    assert llm.calls == ["player integration", "director plan"]
    director = next(c for c in state.trace if c.label == "director plan")
    prompt = director.messages[0]["content"]
    assert "SECRET-she-works-for-arasaka." in prompt and "FACT-the-bar-is-a-front." in prompt
    assert "She sold the shard." not in prompt
    [entry] = client.get(PREPARED).json()
    assert entry["ok"] and not entry["edited"]


# --- step 2 -----------------------------------------------------------------------------------------------------


def edited_step2(client) -> dict:
    s = client.get(ONE).json()
    body = {k: s[k] for k in ("player_integration", "scene", "threads", "arc", "events")}
    body["arc"]["milestones"][-1]["title"] = "CLIMAX-the-bar-burns"
    body["player_integration"]["npc_views"][0]["stance"] = "STANCE-trusting"
    return body


def test_a_step_2_edit_is_saved_read_back_and_marked(client, services):
    r = client.put(ONE, json=edited_step2(client))
    assert r.status_code == 200, r.text
    s = client.get(ONE).json()
    assert s["arc"]["milestones"][-1]["title"] == "CLIMAX-the-bar-burns"
    # the NPC's view is its record's stance toward the player, as the player stage makes it
    assert s["characters"][0]["stance_toward_player"] == "STANCE-trusting"
    assert s["stages"]["director"]["detail"] == "edited on the card screen"
    [entry] = client.get(PREPARED).json()
    assert entry["edited"] and entry["ok"]

    r = client.delete(f"{ONE}/edits")
    assert r.json()["discarded"] is True
    assert client.get(ONE).json()["arc"]["milestones"][-1]["title"] == "Step 3"
    assert client.get(PREPARED).json()[0]["edited"] is False


def test_a_bad_step_2_edit_is_refused_and_nothing_is_written(client, services):
    body = edited_step2(client)
    body["arc"]["milestones"][0]["thread_ids"] = ["t9"]
    body["threads"].append(body["threads"][0])
    r = client.put(ONE, json=body)
    assert r.status_code == 400
    assert r.json()["problems"] == [
        "Milestone m1 references unknown thread id 't9'.",
        "Two threads have the id 't1'.",
    ]
    assert services.storage.prepared.load_edited(CARD.card_id, KEY, 0) is None
    assert client.get(ONE).json()["arc"]["milestones"][-1]["title"] == "Step 3"
    assert client.put(f"{PREPARED}/{KEY}/1", json=edited_step2(client)).status_code == 404


def test_a_game_from_the_edited_steps_carries_the_edited_text(client, services):
    """A new game of the card prepared for the player is built on both steps as edited: the director's prompt of
    its first turn has the edited climax and the edited secret."""
    assert client.put(ANALYSIS, json=edited_step1(client)).status_code == 200
    llm = services.models.get().planner
    llm.outputs = step2()
    asyncio.run(
        ingest.prepare_card(
            ingest.new_session(CARD, KAEL, "", 0),
            CARD,
            llm,
            cache=services.storage.cache,
            prepared=services.storage.prepared,
        )
    )
    assert client.put(ONE, json=edited_step2(client)).status_code == 200

    base = services.storage.prepared.load(CARD.card_id, KEY, 0)
    assert base is not None
    game = story.new_game(base, CARD.greeting(0), 0)
    planner = FakeLLM(
        {
            "opening": [NarrationPlan(beat_sheet=sheet(outcome=""))],
            "interpreter": [PlayerAction(summary="Kael waits", materiality="material")],
            "director": [DirectorTurn(candidates=[BeatCandidate(description="Lucy talks")])],
            "actor": [],
            "adjudicator": [Adjudication(beat_sheet=sheet(), turn_summary="Kael waits.")],
        }
    )
    writer = FakeLLM({}, prose=["The bar is loud."] + ["Lucy talks."] * 4, model="fake-writer")
    m = models(planner, writer)
    asyncio.run(story.start_game(game, m))
    asyncio.run(run_turn(game, "I wait.", m))
    director = next(
        c for e in game.transcript if e.step for c in e.step.calls if c.label == "director turn"
    )
    prompt = director.messages[0]["content"]
    assert "CLIMAX-the-bar-burns" in prompt
    assert game.npc_state["lucy"].stance_toward_player == "STANCE-trusting"
    secrets = [
        c.messages[0]["content"]
        for e in game.transcript
        if e.step
        for c in e.step.calls
        if "SECRET-she-works-for-arasaka." in c.messages[0]["content"]
    ]
    assert secrets  # an actor's or the director's prompt has the edited secret


def test_an_edited_step_2_is_dropped_with_the_step_1_it_was_built_on(tmp_path):
    """Built on a step 1 that is no longer the card's (a new analysis under new prompts), it is not used."""
    llm = FakeLLM(step1() | step2())
    state = prepare(llm, tmp_path)
    cache = CardCache(tmp_path / "cache", "v")
    prepared = PreparedCache(tmp_path / "cache" / "prepared", "v", step1=cache)
    assert state.arc is not None
    state.arc.milestones[-1].title = "CLIMAX-edited"
    prepared.save_edited(state)
    loaded = prepared.load(CARD.card_id, KEY, 0)
    assert loaded is not None and loaded.arc is not None
    assert loaded.arc.milestones[-1].title == "CLIMAX-edited"

    # a new prompt version: step 1 is analysed again (another fact), and the edited step 2 is not taken
    llm.outputs = step1() | step2()
    llm.outputs["analyze"][0] = CardAnalysis(canon_facts=["The bar is called the Forlorn Hope."])
    llm.calls.clear()
    again = prepare(llm, tmp_path, "v2")
    assert llm.calls[0] == "card analysis" and llm.calls[-1] == "director plan"
    assert again.arc is not None and again.arc.milestones[-1].title == "Step 3"
    later = PreparedCache(
        tmp_path / "cache" / "prepared", "v2", step1=CardCache(tmp_path / "cache", "v2")
    )
    assert [e["edited"] for e in later.list(CARD.card_id)] == [False]
