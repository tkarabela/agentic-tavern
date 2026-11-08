"""Scheduler: which present NPCs act this turn. Deterministic: scored on being addressed or targeted, the director's
urgency, their role and how long they have been quiet."""

from typing import TYPE_CHECKING

from agentic_tavern.game import prompts as P
from agentic_tavern.game.enums import StepKind
from agentic_tavern.game.ids import is_adhoc
from agentic_tavern.game.steps import SchedulerStep, ScheduleScore
from agentic_tavern.game.transcript import step
from agentic_tavern.models import CastRole

if TYPE_CHECKING:
    from agentic_tavern.game.context import TurnContext
    from agentic_tavern.game.llm_schemas import PlayerAction
    from agentic_tavern.game.state import GameState

    from . import Turn

MAX_ACTORS = 2
SCHEDULE_THRESHOLD = 2.0


def schedule(
    game: GameState, action: PlayerAction, urgent: set[str]
) -> tuple[list[ScheduleScore], list[str]]:
    """Score present NPCs; pick up to MAX_ACTORS above the threshold (zero is a valid answer)."""
    chars = P.characters(game)
    scores: list[ScheduleScore] = []
    for cid in game.scene.present_character_ids:
        # a newcomer not yet promoted has no actor: the adjudicator voices them
        if cid not in chars or is_adhoc(chars[cid]):
            continue
        parts: dict[str, float] = {}
        if cid in action.addressed_character_ids:
            parts["addressed"] = 5
        if cid in action.target_ids:
            parts["targeted"] = 3
        if cid in urgent:
            parts["director"] = 2
        if chars[cid].role == CastRole.PRIMARY:
            parts["primary"] = 1
        last = game.npc_state[cid].last_spoke_turn if cid in game.npc_state else -1
        since = game.turn - last if last >= 0 else game.turn
        parts["fairness"] = min(3.0, 0.5 * since)
        scores.append(
            {
                "id": cid,
                "name": chars[cid].name,
                "score": round(sum(parts.values()), 2),
                "parts": parts,
            }
        )
    scores.sort(key=lambda s: s["score"], reverse=True)
    picked = [s["id"] for s in scores if s["score"] >= SCHEDULE_THRESHOLD][:MAX_ACTORS]
    return scores, picked


async def run(game: GameState, ctx: TurnContext, turn: Turn) -> None:  # noqa: ARG001 - the uniform stage signature
    async with step(game, StepKind.SCHEDULER) as st:
        scores, turn.picked = schedule(game, turn.action, turn.urgent)
        st.summary = ", ".join(f"{s['name']} {s['score']:g}" for s in scores) or "no NPCs present"
        st.summary += f" · picked: {', '.join(P.name_of(game, c) for c in turn.picked) or 'nobody'}"
        st.data = SchedulerStep(
            scores=scores, picked=turn.picked, threshold=SCHEDULE_THRESHOLD, max_actors=MAX_ACTORS
        ).model_dump()
