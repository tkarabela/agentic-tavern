from typing import TYPE_CHECKING

import pytest

from agentic_tavern import nlp
from agentic_tavern.game import story
from agentic_tavern.models import (
    CharacterRecord,
    DirectorArc,
    Goals,
    Milestone,
    PlayerProfile,
    SceneSnapshot,
    SeedEvent,
    SessionState,
    Thread,
    Voice,
)

if TYPE_CHECKING:
    from agentic_tavern.game.state import GameState


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers", "embedding_model: the test may load the real embedding model"
    )


@pytest.fixture(autouse=True)
def _no_embedding_model(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """Recall is on by default (TASK-009): keep the tests off the real model (a 2.4 GB download), as if it could not
    be loaded, unless marked ``embedding_model``. Tests that fake ``nlp.rank`` are unaffected."""
    if request.node.get_closest_marker("embedding_model") is None:
        monkeypatch.setattr(nlp, "_model", lambda key, factory: None)


@pytest.fixture
def base_state() -> SessionState:
    """A small ingested session (Lucy, Maine, Kiwi; two threads) shared by the game tests."""
    return SessionState(
        card_id="test-card",
        card_name="Test",
        source_file="t.png",
        run_id="run1",
        player=PlayerProfile(name="Kael"),
        characters=[
            CharacterRecord(
                id="lucy",
                name="Lucy Kushinada",
                source_card_id="test-card",
                role="primary",
                goals=Goals(immediate=["keep the shard"]),
                secrets=["SECRET-works-for-arasaka"],
                fears=["FEAR-the-moon"],
                backstory="BACKSTORY-orphan",
                appearance="silver bob",
                voice=Voice(sample_lines=["Took you long enough."]),
            ),
            CharacterRecord(id="maine", name="Maine", source_card_id="test-card", role="secondary"),
            CharacterRecord(id="kiwi", name="Kiwi", source_card_id="test-card", role="secondary"),
        ],
        threads=[Thread(id="t1", title="The shard"), Thread(id="t2", title="The debt")],
        scene=SceneSnapshot(
            location="Bar",
            present_character_ids=["lucy", "maine", "player"],
            notable_objects=["a shard"],
        ),
        arc=DirectorArc(
            premise="p",
            milestones=[Milestone(id="m1", title="Deal"), Milestone(id="m2", title="Crew")],
        ),
        events=[
            SeedEvent(
                id="e1",
                description="Lucy stole the shard",
                actor_ids=["lucy"],
                witness_ids=["player"],
            )
        ],
    )


@pytest.fixture
def game(base_state: SessionState) -> GameState:
    """A new game of ``base_state`` (no opening written yet)."""
    return story.new_game(base_state, "first message")
