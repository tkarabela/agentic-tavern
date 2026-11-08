"""Promote: a person introduced in play (``GameWorld.extras``) who keeps acting or speaking becomes an actor of their
own. One planner call builds their character record from the events they took part in; from the next turn the
scheduler can pick them like a card character. Runs after the turn's prose, so it never delays it, and a failed call
only leaves them voiced by the adjudicator a while longer."""

import contextlib
from typing import TYPE_CHECKING

from agentic_tavern.game import prompts as P
from agentic_tavern.game.enums import StepKind
from agentic_tavern.game.ids import is_adhoc
from agentic_tavern.game.knowledge import known
from agentic_tavern.game.llm_schemas import Promotion
from agentic_tavern.game.steps import PromoteStep
from agentic_tavern.game.transcript import step
from agentic_tavern.models import CastRole, CharacterRecord

if TYPE_CHECKING:
    from agentic_tavern.game.context import TurnContext
    from agentic_tavern.game.state import GameState

    from . import Turn

PROMOTE_AFTER = 3  # turns a newcomer acted or spoke in before they get an actor of their own
RETRY_AFTER = 5  # turns to wait after a failed promotion
MAX_PER_TURN = 1  # promotions per turn (each is a planner call)


def due(game: GameState) -> list[str]:
    """The voiced newcomers who have acted or spoken in enough turns to become actors, longest-serving first."""
    out = []
    for c in game.extras:
        rt = game.npc_state.get(c.id)
        if not is_adhoc(c) or rt is None or len(set(rt.seen_turns)) < PROMOTE_AFTER:
            continue
        if rt.promotion_failed_turn >= 0 and game.turn - rt.promotion_failed_turn < RETRY_AFTER:
            continue
        out.append(c.id)
    return out[:MAX_PER_TURN]


def promoted(game: GameState, cid: str, p: Promotion) -> CharacterRecord:
    """``cid``'s new record: the promotion's, under the same id and name (their knowledge and ledger carry over)."""
    old = P.characters(game)[cid]
    data = p.model_dump(exclude={"stance_toward_player", "history_with_player"})
    return CharacterRecord(
        **data
        | {
            "name": old.name,
            "summary": data["summary"] or old.summary,
        },
        id=cid,
        source_card_id=old.source_card_id,
        role=CastRole.SECONDARY,
        stance_toward_player=p.stance_toward_player,
        history_with_player=p.history_with_player,
    )


async def _promote(game: GameState, ctx: TurnContext, cid: str) -> None:
    rt = game.npc_state[cid]
    name = P.name_of(game, cid)
    async with step(game, StepKind.PROMOTE, title=f"Promote · {name}") as st:
        data = PromoteStep(
            seen_turns=sorted(set(rt.seen_turns)),
            events=[e.id for e in known(game, cid)[0][-P.PROMOTE_EVENTS :]],
        )
        st.data = data.model_dump()
        try:
            p = await ctx.planner.structured(
                stage="promote",
                label=f"promote: {name}",
                system=P.system(game, P.PROMOTE_SYSTEM),
                user=P.promote_user(game, cid),
                output=Promotion,
                trace=st.calls,
                temperature=0.6,
                require=("summary", "traits"),
            )
        except Exception as exc:
            rt.promotion_failed_turn = game.turn
            data.error = f"{type(exc).__name__}: {exc}"[:500]
            st.data = data.model_dump()
            raise
        record = promoted(game, cid, p)
        game.extras = [record if c.id == cid else c for c in game.extras]
        if p.stance_toward_player:
            rt.stance_toward_player = p.stance_toward_player
        data.character = record
        st.data = data.model_dump()
        st.summary = f"{name} is now an actor: {record.summary}"


async def run(game: GameState, ctx: TurnContext, turn: Turn) -> None:  # noqa: ARG001 - the uniform stage signature
    """A failed promotion shows in its step and never fails the turn."""
    for cid in due(game):
        # recorded in the step; the newcomer stays voiced by the adjudicator
        with contextlib.suppress(Exception):
            await _promote(game, ctx, cid)
