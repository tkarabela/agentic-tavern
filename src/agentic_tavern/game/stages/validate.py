"""Validate: deterministic checks of the finished turn, reported as warnings (with the writer's and any prompt cuts)."""

from typing import TYPE_CHECKING

from agentic_tavern.game import prompts as P
from agentic_tavern.game.enums import EntryKind, StepKind
from agentic_tavern.game.ids import is_adhoc, resolve_one
from agentic_tavern.game.narration import CUT_ADVICE
from agentic_tavern.game.steps import ValidateStep
from agentic_tavern.game.transcript import step
from agentic_tavern.models import PLAYER_ID

if TYPE_CHECKING:
    from agentic_tavern.game.context import TurnContext
    from agentic_tavern.game.llm_schemas import ActorProposal, Adjudication
    from agentic_tavern.game.state import GameState

    from . import Turn


def validate_turn(
    game: GameState, proposals: dict[str, ActorProposal], res: Adjudication
) -> list[str]:
    warnings = []
    chars = P.characters(game)
    present = set(game.scene.present_character_ids)
    rejected = {resolve_one(game, r.source) for r in res.rejected}
    in_sheet: set[str] = set()
    for m in res.beat_sheet.moments:
        cid = resolve_one(game, m.who, allow_player=True)
        if cid == PLAYER_ID and (m.says or m.does):
            warnings.append(f"Beat sheet scripts the player: “{(m.says or m.does)[:80]}”")
        elif cid in chars:
            in_sheet.add(cid)
            # a newcomer not yet promoted has no proposal: the adjudicator voices them
            if m.says and cid not in proposals and not is_adhoc(chars[cid]):
                warnings.append(
                    f"Adjudicator gave lines to {chars[cid].name}, who did not act this beat."
                )
            if cid not in present and cid not in proposals:
                warnings.append(f"{chars[cid].name} appears in the beat but is not present.")
    for cid, p in proposals.items():
        if (p.speech_intent or p.action) and cid not in in_sheet and cid not in rejected:
            warnings.append(f"{chars[cid].name}'s proposal was dropped without a rejection.")
    return warnings


def planner_cuts(game: GameState, first: int) -> list[str]:
    """Planner calls since transcript index ``first`` whose prompt the server cut (writer cuts are reported apart)."""
    return [
        f"Planner prompt cut by the server ({c.label}): {c.context_warning}. {CUT_ADVICE}"
        for e in game.transcript[first:]
        if e.kind == EntryKind.STEP and e.step and e.step.name != StepKind.WRITER
        for c in e.step.calls
        if c.context_warning
    ]


async def run(game: GameState, ctx: TurnContext, turn: Turn) -> None:  # noqa: ARG001 - the uniform stage signature
    async with step(game, StepKind.VALIDATE) as st:
        warnings = (
            turn.warnings
            + validate_turn(game, turn.proposals, turn.res)
            + planner_cuts(game, turn.first)
        )
        st.summary = f"{len(warnings)} warning(s)" if warnings else "ok"
        st.data = ValidateStep(warnings=warnings).model_dump()
