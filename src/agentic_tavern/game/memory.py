"""Consolidation at scene close (TASK-055): each character who witnessed a closing scene gets one to five memories of
it, and its actor is shown them in place of raw events of earlier scenes, by size (TASK-082).

One planner call per principal (a card character or a person promoted to an actor) who knows any event of the scene,
run by the record lane (``record_lane``) after the closing prose. The request holds only what that character knows of
the scene, numbered; the model cites numbers and code maps them to ids (RES-006 §5.2). Code then checks every memory
(RES-010.F4): its sources are events the character knows, its names, numbers and codes occur in them, and it holds
nothing the leak guard (``knowledge.leaks``) finds only in events the character does not know. The faults are shown
to the call once for a repair (``LLMClient.structured``'s ``check``); a memory that still fails is dropped, and the
drop is logged with its reasons. Nothing is rewritten. A failed call leaves the character with its raw events, as
without consolidation (RES-006 rule 8).
"""

import asyncio
import contextlib
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

from agentic_tavern.models import PLAYER_ID

from . import knowledge as K
from . import prompts as P
from .enums import EntryKind, EventSource, StepKind
from .ids import cast, is_adhoc
from .llm_schemas import SceneMemories, SceneMemory
from .state import DroppedMemory, EventRecord, MemoryRecord
from .steps import ConsolidateStep
from .transcript import step

if TYPE_CHECKING:
    from .context import TurnContext
    from .state import GameState

MAX_MEMORIES = 5  # per character and scene
MEMORY_SENTENCES = 2  # TASK-082: the length CONSOLIDATE_SYSTEM asks for ("in one or two sentences")
EARLIER_MEMORIES = 5  # the character's latest memories of earlier scenes, shown for continuity
IMPORTANCE = (1, 10)


def scene_events(game: GameState, scene: int) -> list[EventRecord]:
    """The scene's events, as the ledger holds them after the closing turn (seed events are not of a scene)."""
    return [e for e in game.ledger if e.scene == scene and e.source != EventSource.SEED]


def principals(game: GameState, scene: int) -> list[str]:
    """The characters with an actor of their own (the card's, and people promoted) who know any event of ``scene``:
    present at its close, or there for part of it."""
    events = scene_events(game, scene)
    out = []
    for c in cast(game):
        if is_adhoc(c):
            continue
        ids = set(game.knowledge.get(c.id, []))
        if any(e.id in ids for e in events):
            out.append(c.id)
    return out


@dataclass
class Request:
    """One character's consolidation request: what it knows of the scene, numbered, and the people in it."""

    cid: str
    scene: int
    events: list[EventRecord]  # numbered from 1
    people: list[str]  # numbered from 1: the character, the player, then the others in its events
    system: str
    user: str
    known: str  # ``knowledge.viewer_text``, for the leak guard
    known_tokens: set[str]  # its words (``knowledge.tokens``): the names the character may use


def build(game: GameState, cid: str, scene: int) -> Request:
    ids = set(game.knowledge.get(cid, []))
    events = [e for e in scene_events(game, scene) if e.id in ids]
    people = [cid, PLAYER_ID]
    for e in events:
        people += [p for p in (*e.actor_ids, *e.witness_ids) if p not in people]
    perceived = [
        line
        for e in game.transcript
        if e.scene == scene and e.kind == EntryKind.PLAYER and K.witnessed(e, cid)
        for line in [K.seen_by(e, cid).strip()]
        if line
    ]
    earlier = [m for m in game.memories if m.character_id == cid and m.scene < scene][
        -EARLIER_MEMORIES:
    ]
    user = P.consolidate_user(game, cid, scene, events, people, perceived, earlier)
    known = K.viewer_text(game, cid)
    return Request(
        cid=cid,
        scene=scene,
        events=events,
        people=people,
        system=P.system(game, P.consolidate_system(game, cid)),
        user=user,
        known=known,
        known_tokens=K.tokens(known),
    )


def _sources_text(game: GameState, req: Request, m: SceneMemory) -> str:
    """The text a memory's names, numbers and codes must come from: its cited events (with where they happened) and
    the names of the people in the request."""
    cited = [req.events[n - 1] for n in m.sources if 1 <= n <= len(req.events)]
    return "\n".join(
        [f"{e.location} {e.description}" for e in cited] + [P.name_of(game, p) for p in req.people]
    )


def faults(game: GameState, req: Request, m: SceneMemory) -> list[str]:
    """What is wrong with one memory, each a sentence the repair call can act on (empty: it is kept)."""
    out = []
    if not m.text.strip():
        return ["it has no text"]
    if not m.sources:
        out.append("it cites no event: give the numbers of the events it comes from")
    bad = [n for n in m.sources if not 1 <= n <= len(req.events)]
    if bad:
        out.append(
            f"it cites {', '.join(map(str, bad))}, which {'is' if len(bad) == 1 else 'are'} not in the list"
        )
    if m.claim_by and not 1 <= m.claim_by <= len(req.people):
        out.append(f"claim_by {m.claim_by} is not in the people list")
    out += [
        f"“{span}” occurs {reason}: leave it out"
        for span, reason in K.Guard(game, req.cid, req.known, req.known_tokens).leaks(m.text)
    ]
    if not bad and m.sources:
        # a number or a code must be in the events it cites; a name may be anything the character knows (its own
        # ship, a person met before: EXP-096), the leak guard having refused what it does not know
        cited = K.tokens(_sources_text(game, req, m))
        for t in sorted(K.distinctive(m.text)):
            if _in(t, cited) or (not any(c.isdigit() for c in t) and _in(t, req.known_tokens)):
                continue
            span = m_.group() if (m_ := K.phrase(t).search(m.text)) else t
            what = "a number or a code" if any(c.isdigit() for c in t) else "a name"
            out.append(
                f"“{span}” ({what}) is not in the events it cites: use their words, or cite the event that has it"
            )
    return out


def _in(token: str, allowed: set[str]) -> bool:
    """A possessive or a hyphenated form of an allowed word is allowed ('Katya-style' of 'Katya')."""
    parts = re.split(r"[-'’]", token)  # noqa: RUF001 - a curly apostrophe
    return all(p in allowed or not p for p in parts)


def problems(game: GameState, req: Request, ans: SceneMemories) -> list[str]:
    """The answer's faults for the repair call, by memory number."""
    out = []
    if not ans.memories and req.events:
        out.append("Write at least one memory.")
    if len(ans.memories) > MAX_MEMORIES:
        out.append(f"Write at most {MAX_MEMORIES} memories, the most important.")
    for i, m in enumerate(ans.memories, 1):
        out += [f"Memory {i}: {f}." for f in faults(game, req, m)]
    return out


# a sentence ends at . ! ? or … (and a closing quote or bracket), before a space and a capital, a digit or an opening
# quote; not after a title or an initial ("Dr. Sato", "J. Pell")
_SENTENCE_END = re.compile(r"([.!?…]+)[\"”’')\]]*(?=\s+[\"“‘(]?[A-Z0-9])")  # noqa: RUF001 - curly quotes
_NOT_AN_END = re.compile(r"(?<![\w.])(?:Mr|Mrs|Ms|Dr|St|Jr|Sr|Prof|Mt|[A-Z])\.$")


def capped(text: str, sentences: int = MEMORY_SENTENCES) -> tuple[str, str]:
    """(``text`` cut after its first ``sentences`` sentences, the rest; empty when it has no more). TASK-082: a memory
    longer than the consolidation prompt asks for costs the actor's prompt more raw events."""
    count = 0
    for m in _SENTENCE_END.finditer(text):
        if _NOT_AN_END.search(text[: m.end(1)]):
            continue
        count += 1
        if count == sentences:
            return text[: m.end()], text[m.end() :].strip()
    return text, ""


def kept(
    game: GameState, req: Request, ans: SceneMemories
) -> tuple[list[MemoryRecord], list[DroppedMemory], dict[str, str]]:
    """The answer's memories that pass every check (at most ``MAX_MEMORIES``), each cut to ``MEMORY_SENTENCES``
    (TASK-082); the dropped ones with why; and what was cut off, by memory id."""
    keep: list[MemoryRecord] = []
    drop: list[DroppedMemory] = []
    cut: dict[str, str] = {}
    lo, hi = IMPORTANCE
    for m in ans.memories:
        why = faults(game, req, m)
        sources = [req.events[n - 1].id for n in m.sources if 1 <= n <= len(req.events)]
        if not why and len(keep) >= MAX_MEMORIES:
            why = [f"more than {MAX_MEMORIES} memories"]
        if why:
            drop.append(
                DroppedMemory(
                    character_id=req.cid,
                    scene=req.scene,
                    turn=game.turn,
                    text=m.text.strip(),
                    source_event_ids=sources,
                    reasons=why,
                )
            )
            continue
        text, rest = capped(m.text.strip())
        mid = f"M{req.scene}.{req.cid}.{len(keep) + 1}"
        if rest:
            cut[mid] = rest
        keep.append(
            MemoryRecord(
                id=mid,
                character_id=req.cid,
                scene=req.scene,
                turn=game.turn,
                text=text,
                importance=min(hi, max(lo, m.importance)),
                source_event_ids=list(dict.fromkeys(sources)),
                about=list(
                    dict.fromkeys(req.people[n - 1] for n in m.about if 1 <= n <= len(req.people))
                ),
                claim_by=req.people[m.claim_by - 1] if 1 <= m.claim_by <= len(req.people) else "",
            )
        )
    return keep, drop, cut


async def consolidate(game: GameState, ctx: TurnContext, cid: str, scene: int) -> None:
    """One character's memories of ``scene``, added to the log. Raises if the call fails (after recording it)."""
    name = P.name_of(game, cid)
    async with step(game, f"{StepKind.CONSOLIDATE}:{cid}", title=f"Memories · {name}") as st:
        req = build(game, cid, scene)
        data = ConsolidateStep(scene=scene, character_id=cid, events=[e.id for e in req.events])
        st.data = data.model_dump()
        try:
            ans = await ctx.planner.structured(
                stage="consolidate",
                label=f"memories: {name}",
                system=req.system,
                user=req.user,
                output=SceneMemories,
                trace=st.calls,
                temperature=0.3,
                check=lambda a: problems(game, req, a),
                session=game.game_id,
            )
        except Exception as exc:
            data.error = f"{type(exc).__name__}: {exc}"[:500]
            st.data = data.model_dump()
            raise
        data.memories, data.dropped, data.cut = kept(game, req, ans)
        game.memories += data.memories
        game.dropped_memories += data.dropped
        st.data = data.model_dump()
        st.summary = (
            f"scene {scene + 1}: {len(data.memories)} memory(ies)"
            + (f" · {len(data.dropped)} dropped" if data.dropped else "")
            + (f" · {len(data.cut)} cut" if data.cut else "")
        )
    game.touch()


async def consolidate_scene(game: GameState, ctx: TurnContext, scene: int) -> None:
    """Every principal's memories of ``scene``, in parallel; a failed call shows in its step and costs only that
    character's memories (it keeps its raw events)."""
    # a memory of this scene already in the log (a lane cut short and run again) is not written twice
    done = {m.character_id for m in game.memories if m.scene == scene}
    work = [
        consolidate(game, ctx, cid, scene) for cid in principals(game, scene) if cid not in done
    ]
    with contextlib.suppress(Exception):
        await asyncio.gather(*work, return_exceptions=True)
