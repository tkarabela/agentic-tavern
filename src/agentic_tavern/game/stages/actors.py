"""Actors: each scheduled NPC proposes what it does, in parallel, each seeing only its own view of the world
(``[memory] recall`` adds the older events most like this beat)."""

import asyncio
from typing import TYPE_CHECKING

from agentic_tavern import nlp
from agentic_tavern.game import held as H
from agentic_tavern.game import prompts as P
from agentic_tavern.game.budget import planner_budget
from agentic_tavern.game.knowledge import perceived_by, recall_candidates
from agentic_tavern.game.llm_schemas import ActorProposal
from agentic_tavern.game.planner_checks import actor_problems
from agentic_tavern.game.steps import ActorStep
from agentic_tavern.game.transcript import step

if TYPE_CHECKING:
    from agentic_tavern.game.context import TurnContext
    from agentic_tavern.game.llm_schemas import PlayerAction
    from agentic_tavern.game.state import EventRecord, GameState

    from . import Turn


async def recall(
    game: GameState, ctx: TurnContext, picked: list[str], action: PlayerAction
) -> tuple[dict[str, list[EventRecord]], dict[str, dict]]:
    """[memory] recall: for each acting NPC, the older events most similar to this beat, filling the [game] budget its
    shorter recent window leaves (``recall_candidates``). An NPC is left out (the plain cap) if the model fails."""
    recalled: dict[str, list[EventRecord]] = {}
    trace: dict[str, dict] = {}
    for cid in picked:
        older, k = recall_candidates(game, cid, ctx.game, ctx.memory)
        if not older or not k:
            recalled[cid], trace[cid] = [], {"recalled": [], "candidates": len(older), "ms": 0}
            continue
        sims, ms = await nlp.run(
            nlp.rank,
            ctx.memory,
            ctx.cache_dir,
            P.memory_query(game, cid, action),
            [e.description for e in older],
        )
        if sims is None:
            continue
        best = sorted(range(len(older)), key=lambda i: -sims[i])[:k]
        recalled[cid] = [older[i] for i in sorted(best)]  # in ledger order
        trace[cid] = {"recalled": [e.id for e in recalled[cid]], "candidates": len(older), "ms": ms}
    return recalled, trace


async def similarity(
    game: GameState, ctx: TurnContext, cid: str, action: PlayerAction, listed: set[str]
) -> dict[str, float] | None:
    """[facts] asked = "similarity" (TASK-070): each fact ``cid``'s block could show, scored against the turn by the
    recall's query and model; None (the words choose) if the model cannot be used."""
    cands = H.candidates(game, cid, listed)
    if not cands:
        return {}
    sims, _ = await nlp.run(
        nlp.rank,
        ctx.memory,
        ctx.cache_dir,
        P.memory_query(game, cid, action),
        [b for _, b in cands],
    )
    if sims is None:
        return None
    return {f.id: s for (f, _), s in zip(cands, sims, strict=True)}


async def _act(
    game: GameState,
    ctx: TurnContext,
    turn: Turn,
    cid: str,
    recalled: list[EventRecord] | None,
    memory: dict | None,
) -> None:
    async with step(game, f"actor:{cid}", title=f"Actor · {P.name_of(game, cid)}") as st:
        reads = "actor" in ctx.facts.prompts  # TASK-067
        held = None
        if reads:
            # TASK-082, [facts] in_place_of_recalled: the block takes its room from the recalled events, the oldest
            # first. TASK-086: the room is taken before the block is chosen, so a fact whose event gave way is not
            # left out as listed raw; the events the block did not need come back after.
            every, gave_way = recalled, None
            if recalled and ctx.facts.in_place_of_recalled:
                recalled, gave_way = P.recalled_beside(
                    recalled, P.held_room(H.HELD_FACTS_TOKENS), own=cid
                )
            listed = P.listed_raw(
                game,
                cid,
                ctx.game,
                recalled,
                mem=ctx.memory,
                consolidation=ctx.memory.consolidation,
            )
            sims = (
                await similarity(game, ctx, cid, turn.action, listed)
                if ctx.facts.asked == "similarity"
                else None
            )
            held = H.actor_block(
                game,
                cid,
                [perceived_by(turn.action, cid)],
                listed=listed,
                cadence=ctx.facts.cadence,
                sims=sims,
            )
            if every and gave_way is not None:
                shown = set(held.data.shown)
                from_shown = {f.event_id for f in game.facts if f.id in shown}
                recalled, gave_way = P.given_back(
                    every, gave_way, held.section, from_shown, own=cid
                )
                if memory is not None:
                    memory = {**memory, "gave_way": gave_way}
        system = P.actor_system(game, cid, facts=reads)
        proposal = await ctx.planner.structured(
            stage="actor",
            label=f"actor: {P.name_of(game, cid)}",
            system=system,
            user=P.actor_user(
                game,
                cid,
                turn.action,
                recalled,
                settings=ctx.game,
                mem=ctx.memory,
                budget=planner_budget(ctx, "actor", system, ActorProposal),
                consolidation=ctx.memory.consolidation,
                held=held.section if held else None,
            ),
            output=ActorProposal,
            trace=st.calls,
            temperature=0.8,
            require=("intent",),
            check=lambda p: actor_problems(game, cid, p),
            session=game.game_id,
        )
        turn.proposals[cid] = proposal
        said = f"says: {proposal.speech_intent}" if proposal.speech_intent else ""
        st.summary = " ".join(
            x
            for x in (
                f"[{proposal.mood}]",
                proposal.intent,
                said,
                proposal.action and f"*{proposal.action}*",
            )
            if x
        )
        st.data = ActorStep(
            **proposal.model_dump(), memory=memory, facts=held.data if held else None
        ).model_dump(exclude=None if held else {"facts"})


async def run(game: GameState, ctx: TurnContext, turn: Turn) -> None:
    """A failed actor only drops out of the beat (its step shows the error)."""
    recalled, memory = (
        await recall(game, ctx, turn.picked, turn.action) if ctx.memory.recalls else ({}, {})
    )
    await asyncio.gather(
        *(_act(game, ctx, turn, c, recalled.get(c), memory.get(c)) for c in turn.picked),
        return_exceptions=True,
    )
    # in the scheduler's order, not the order they finished in
    turn.proposals = {c: turn.proposals[c] for c in turn.picked if c in turn.proposals}
