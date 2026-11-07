"""Ingestion's checks on what the models produced (no LLM)."""

from agentic_tavern.ingest import validate_state
from agentic_tavern.models import (
    Milestone,
    NPCView,
    PlayerIntegration,
    SeedEvent,
    Surprise,
    Thread,
    Voice,
)


def test_a_complete_state_has_only_the_expected_gaps(base_state):
    # the fixture's minor characters have no goals or voice, and its milestones no completion conditions
    assert validate_state(base_state) == [
        "Character 'Maine' has no goals.",
        "Character 'Maine' has no voice sample lines.",
        "Character 'Kiwi' has no goals.",
        "Character 'Kiwi' has no voice sample lines.",
        "Arc has only 2 milestones.",
        "Milestone m1 has no completion condition.",
        "Milestone m2 has no completion condition.",
    ]


def test_unknown_ids_are_reported_where_they_appear(base_state):
    s = base_state
    for c in s.characters:
        c.goals.immediate, c.voice = ["x"], Voice(sample_lines=["x"])
    s.threads.append(Thread(id="t3", title="Ghost", involved_character_ids=["ghost", "player"]))
    assert s.scene is not None and s.arc is not None
    s.scene.active_thread_ids = ["t1", "t9"]
    s.arc.milestones = [
        Milestone(id=f"m{i}", title="x", completion_condition="done", thread_ids=["t1"])
        for i in range(3)
    ]
    s.arc.milestones[2].involved_character_ids = ["nobody"]
    s.events.append(SeedEvent(id="e2", description="x", witness_ids=["stranger"]))
    assert validate_state(s) == [
        "Thread t3 references unknown character id 'ghost'.",
        "Opening scene references unknown thread id 't9'.",
        "Milestone m2 references unknown character id 'nobody'.",
        "Event e2 references unknown character id 'stranger'.",
    ]


def test_surprises_must_follow_the_surprise_rule(base_state):
    assert base_state.arc is not None
    base_state.arc.surprises = [
        Surprise(
            id="s1",
            cause_foreshadowing="hinted",
            cost="a friend",
            observable_consequence="the bar burns",
            affected_thread_id="t1",
            player_choice_offered="run or fight",
        ),
        Surprise(id="s2", cause_foreshadowing="hinted", affected_thread_id="t7"),
    ]
    surprise = [w for w in validate_state(base_state) if w.startswith("Surprise")]
    assert surprise == [
        "Surprise s2 references unknown thread id 't7'.",
        "Surprise s2 violates the surprise rule (missing cost, observable_consequence, player_choice_offered).",
    ]
    base_state.arc.surprises[1].affected_thread_id = ""
    assert "Surprise s2 does not alter an existing thread." in validate_state(base_state)


def test_player_integration_covers_every_npc_and_leaves_the_player_free(base_state):
    base_state.player_integration = PlayerIntegration(
        npc_views=[NPCView(character_id="lucy"), NPCView(character_id="maine")],
        hooks=["Lucy needs a runner.", "Kael decides to help Lucy."],
    )
    warnings = validate_state(base_state)
    assert "Player integration has no NPC view for 'kiwi'." in warnings
    assert "Hook may decide the player's action: 'Kael decides to help Lucy.'" in warnings
    assert not any("Lucy needs a runner" in w for w in warnings)
    base_state.characters = []
    assert "No character records were produced." in validate_state(base_state)
