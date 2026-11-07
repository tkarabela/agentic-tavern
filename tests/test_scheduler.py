"""The scheduler: which NPCs act this turn."""

from agentic_tavern.game.llm_schemas import (
    PlayerAction,
)
from agentic_tavern.game.stages.scheduler import schedule


def test_scheduler_scores_addressed_and_fairness(game):
    game.turn = 3
    game.npc_state["maine"].last_spoke_turn = 2
    action = PlayerAction(summary="talks", addressed_character_ids=["maine"])
    scores, picked = schedule(game, action, urgent=set())
    by_id = {s["id"]: s for s in scores}
    assert by_id["maine"]["parts"]["addressed"] == 5
    assert by_id["lucy"]["parts"]["fairness"] == 1.5  # never spoke: 0.5 * turn
    assert "kiwi" not in by_id  # not present
    assert picked == ["maine", "lucy"]


def test_scheduler_can_pick_nobody(game):
    game.turn = 1
    _, picked = schedule(game, PlayerAction(summary="looks around"), urgent=set())
    assert picked == []
