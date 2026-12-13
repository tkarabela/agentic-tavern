"""Promote: a person introduced in play (``GameWorld.extras``) becomes an actor of their own. It happens on its own
to someone who keeps acting or speaking (after the turn's prose, so it never delays it), or when the player asks
for it ("Make actor", ``sessions.make_actor``), optionally with a brief that is canon. TASK-116.3: the player can
also add a person the story has not met (``/add-character``, ``add_character``): invented by the same kind of call
from their description, an actor from the start, and not present until the story brings them in.

One planner call builds what ingestion builds for a card's characters: the character record, their view of the
player, and backstory events, which join the ledger as seed events known to everyone the call says knows them (a
card character remembers the shared past too). From the next turn the scheduler can pick them like a card
character; a failed call leaves them voiced by the adjudicator."""

import contextlib
from typing import TYPE_CHECKING

from agentic_tavern.game import prompts as P
from agentic_tavern.game.enums import EventSource, StepKind
from agentic_tavern.game.ids import cast, is_adhoc, resolve
from agentic_tavern.game.knowledge import known, mentioning
from agentic_tavern.game.llm_schemas import AddedCharacter, CastingCheck, Promotion
from agentic_tavern.game.record_lane import queue_seed
from agentic_tavern.game.state import EventRecord, NPCRuntime
from agentic_tavern.game.steps import PromoteStep
from agentic_tavern.game.transcript import step
from agentic_tavern.models import CastRole, CharacterRecord
from agentic_tavern.util import unique_id

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from agentic_tavern.game.context import TurnContext
    from agentic_tavern.game.state import GameState

    from . import Turn

PROMOTE_AFTER = 3  # turns a newcomer acted or spoke in before they get an actor of their own
RETRY_AFTER = 5  # turns to wait after a failed promotion
MAX_PER_TURN = 1  # promotions per turn (each is a planner call)
MAX_BACKSTORY = 5  # backstory events kept from one promotion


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
    """``cid``'s new record: the promotion's, under the same id. The name stays the story's; a fuller form of it
    from a brief ("Patrick" -> "Patrick Moore") is taken."""
    old = P.characters(game)[cid]
    name = p.name.strip()
    if not name.lower().startswith(old.name.lower()):
        name = old.name
    data = p.model_dump(exclude={"backstory_events", "name"})
    return CharacterRecord(
        **data | {"summary": data["summary"] or old.summary},
        name=name,
        id=cid,
        source_card_id=old.source_card_id,
        role=CastRole.SECONDARY,
    )


def add_backstory(game: GameState, cid: str, p: Promotion) -> list[EventRecord]:
    """The promotion's backstory events, as seed events in the ledger, known to everyone they name as knowing them
    (always the promoted person). Names that are nobody in the cast are left out."""
    added = []
    taken = {e.id for e in game.ledger}
    for i, pe in enumerate(p.backstory_events[:MAX_BACKSTORY], 1):
        if not pe.description.strip():
            continue
        actors = resolve(game, pe.actor_ids)
        witnesses = resolve(game, pe.witness_ids)
        if cid not in actors and cid not in witnesses:
            witnesses.append(cid)
        rid = f"{cid}.b{i}"
        while rid in taken:
            rid += "'"
        taken.add(rid)
        rec = EventRecord(
            id=rid,
            turn=0,
            scene=0,
            location=pe.where,
            actor_ids=actors,
            description=pe.description.strip(),
            witness_ids=witnesses,
            public=False,
            source=EventSource.SEED,
        )
        game.ledger.append(rec)
        for k in {*actors, *witnesses}:
            game.knowledge.setdefault(k, []).append(rid)
        added.append(rec)
    return added


async def promote_character(
    game: GameState, ctx: TurnContext, cid: str, brief: str = "", *, manual: bool = False
) -> None:
    """Make ``cid``, a voiced newcomer, an actor. Raises if the call fails (after recording it in the step)."""
    rt = game.npc_state[cid]
    name = P.name_of(game, cid)
    title = f"{'Make actor' if manual else 'Promote'} · {name}"
    async with step(game, StepKind.PROMOTE, title=title) as st:
        data = PromoteStep(
            manual=manual,
            brief=brief.strip(),
            seen_turns=sorted(set(rt.seen_turns)),
            events=[e.id for e in known(game, cid)[0][-P.PROMOTE_EVENTS :]],
            mentions=[e.id for e in mentioning(game, cid, name)[-P.PROMOTE_EVENTS :]],
        )
        st.data = data.model_dump()
        try:
            p = await ctx.planner.structured(
                stage="promote",
                label=f"promote: {name}",
                system=P.system(game, P.PROMOTE_SYSTEM),
                user=P.promote_user(game, cid, brief),
                output=Promotion,
                trace=st.calls,
                temperature=0.6,
                require=("summary", "traits"),
                session=game.game_id,
            )
        except Exception as exc:
            rt.promotion_failed_turn = game.turn
            data.error = f"{type(exc).__name__}: {exc}"[:500]
            st.data = data.model_dump()
            raise
        record = promoted(game, cid, p)
        game.extras = [record if c.id == cid else c for c in game.extras]
        rt.stance_toward_player = p.stance_toward_player or rt.stance_toward_player
        if not rt.current_intent and record.goals.immediate:
            rt.current_intent = record.goals.immediate[0]
        backstory = add_backstory(game, cid, p)
        if backstory:  # TASK-062: their facts, read by the record lane after the turn's own
            queue_seed(game, ctx, f"b:{cid}")
        data.character = record
        data.backstory = [
            f"{e.id} {e.description} — known by {', '.join(P.name_of(game, k) for k in sorted({*e.actor_ids, *e.witness_ids}))}"
            for e in backstory
        ]
        st.data = data.model_dump()
        st.summary = f"{record.name} is now an actor: {record.summary}" + (
            f" · {len(backstory)} backstory event(s)" if backstory else ""
        )
    game.touch()


ADDED_NAME = "a new person"  # the step's title until the call names them


def added_id(game: GameState, name: str) -> str:
    """The id for an added person called ``name``: a person the story only mentioned by that full name (voiced by
    the adjudicator) is that person, who now gets this record; anyone else gets a new id."""
    key = " ".join(name.split()).lower()
    same = next((c for c in game.extras if is_adhoc(c) and c.name.lower() == key), None)
    if same is not None:
        return same.id
    return unique_id(name, {c.id for c in cast(game)}, fallback="npc")


def casting_check(
    game: GameState, ctx: TurnContext, casting_user: str, trace: list, found: list[str]
) -> Callable[[AddedCharacter], Awaitable[list[str]]]:
    """TASK-116.3: the check of an added person's record, a model's reading (as TASK-088's): the problems it finds
    are shown to the casting call once to fix (``LLMClient.structured``'s ``check``). ``found`` collects them for the
    step. A failed check finds nothing: the record stands as it is."""

    async def check(p: AddedCharacter) -> list[str]:
        try:
            res = await ctx.planner.structured(
                stage="promote",
                label="add character: check",
                system=P.system(game, P.ADD_CHARACTER_CHECK_SYSTEM),
                user=P.add_character_check_user(casting_user, p),
                output=CastingCheck,
                trace=trace,
                temperature=0.2,
                session=game.game_id,
            )
        except Exception:  # noqa: BLE001 - the check is a help, never a failure
            return []
        problems = [f"{x.kind}: {x.problem.strip()}" for x in res.problems if x.problem.strip()]
        found.extend(problems)
        return problems

    return check


async def add_character(game: GameState, ctx: TurnContext, description: str) -> str:
    """TASK-116.3: invent the person the player describes (canon), not yet in the story, and give them an actor.
    They are placed nowhere: the director sees them apart (``prompts.not_yet_met_section``) and brings them in
    when the story gives them a way. Returns their id; raises if the call fails (after recording it in the step)."""
    async with step(game, StepKind.PROMOTE, title=f"Add character · {ADDED_NAME}") as st:
        data = PromoteStep(manual=True, added=True, brief=description.strip())
        st.data = data.model_dump()
        user = P.add_character_user(game, description)
        try:
            p = await ctx.planner.structured(
                stage="promote",
                label="add character",
                system=P.system(game, P.ADD_CHARACTER_SYSTEM),
                user=user,
                output=AddedCharacter,
                trace=st.calls,
                temperature=0.7,
                require=("name", "summary", "traits"),
                check=casting_check(game, ctx, user, st.calls, data.checked),
                session=game.game_id,
            )
        except Exception as exc:
            data.error = f"{type(exc).__name__}: {exc}"[:500]
            st.data = data.model_dump()
            raise
        name = " ".join(p.name.split())
        cid = added_id(game, name)
        record = CharacterRecord(
            **p.model_dump(exclude={"backstory_events", "name", "whereabouts"}),
            name=name,
            id=cid,
            source_card_id=game.card_id,
            role=CastRole.SECONDARY,
        )
        game.extras = [c for c in game.extras if c.id != cid] + [record]
        rt = game.npc_state.setdefault(cid, NPCRuntime())
        rt.stance_toward_player = p.stance_toward_player
        rt.current_intent = record.goals.immediate[0] if record.goals.immediate else ""
        rt.added_turn, rt.whereabouts = game.turn, p.whereabouts.strip()
        game.knowledge.setdefault(cid, [])
        backstory = add_backstory(game, cid, p)
        if backstory:  # their facts, read by the record lane as a promotion's are (TASK-062)
            queue_seed(game, ctx, f"b:{cid}")
        data.character = record
        data.backstory = [
            f"{e.id} {e.description} — known by {', '.join(P.name_of(game, k) for k in sorted({*e.actor_ids, *e.witness_ids}))}"
            for e in backstory
        ]
        st.title = f"Add character · {name}"
        st.data = data.model_dump()
        st.summary = f"{name} is added, not in the story yet: {record.summary}" + (
            f" · {len(backstory)} backstory event(s)" if backstory else ""
        )
    game.touch()
    return cid


async def run(game: GameState, ctx: TurnContext, turn: Turn) -> None:  # noqa: ARG001 - the uniform stage signature
    """A failed promotion shows in its step and never fails the turn."""
    for cid in due(game):
        # recorded in the step; the newcomer stays voiced by the adjudicator
        with contextlib.suppress(Exception):
            await promote_character(game, ctx, cid)
