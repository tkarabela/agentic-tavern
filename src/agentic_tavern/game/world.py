"""Changes to the story world that several stages make: threads, the arc's milestones, NPC moods, carried items."""

import re
from typing import TYPE_CHECKING

from .enums import MilestoneStatus, OOCRequest, ThreadStatus
from .ids import resolve, resolve_one
from .llm_schemas import CarriedItem
from .state import NPCRuntime

if TYPE_CHECKING:
    from collections.abc import Iterable

    from agentic_tavern.models import Thread

    from .llm_schemas import MilestoneUpdate, NPCUpdate
    from .state import GameState

# OOC requests that the adjudicator carries out by closing the scene (no new beat from the director this turn)
CLOSING_REQUESTS = {
    OOCRequest.END_CHAPTER: "end the chapter",
    OOCRequest.END_SCENE: "wrap up the scene",
    OOCRequest.SKIP_TIME: "skip ahead in time",
}
ITEM_OVERLAP = 0.75  # carried items sharing this share of their content words are the same item
_ITEM_FILLER = frozenset(
    [
        "a",
        "an",
        "the",
        "of",
        "for",
        "with",
        "from",
        "to",
        "in",
        "on",
        "at",
        "and",
        "some",
        "her",
        "his",
        "their",
        "my",
        "your",
        "its",
        "our",
    ]
)


def add_threads(game: GameState, threads: Iterable[Thread], prefix: str) -> list[str]:
    """Add new threads with unique ids (status open); returns their ids."""
    added = []
    for i, t in enumerate(threads, 1):
        if not t.title:
            continue
        if not t.id or t.id in game.thread_status:
            t.id = f"{prefix}{chr(96 + i)}"
            n = 2
            while t.id in game.thread_status:
                t.id, n = f"{prefix}{chr(96 + i)}{n}", n + 1
        t.involved_character_ids = resolve(game, t.involved_character_ids)
        game.threads.append(t)
        game.thread_status[t.id] = ThreadStatus.OPEN
        added.append(t.id)
    return added


def apply_milestone_updates(game: GameState, updates: Iterable[MilestoneUpdate]) -> list[str]:
    known = {m.id for m in game.arc.milestones}
    progressed = []
    for u in updates:
        if u.milestone_id in known and game.milestone_status.get(u.milestone_id) != u.status:
            game.milestone_status[u.milestone_id] = u.status
            if u.status in (MilestoneStatus.REACHED, MilestoneStatus.ACTIVE):
                progressed.append(u.milestone_id)
            if u.status == MilestoneStatus.REACHED:
                game.last_milestone_turn = game.turn
    if progressed:
        game.last_advance_turn = game.last_arc_turn = game.turn
    return progressed


def apply_npc_updates(game: GameState, updates: Iterable[NPCUpdate]) -> None:
    for u in updates:
        cid = resolve_one(game, u.character_id, allow_player=False)
        if cid:
            rt = game.npc_state.setdefault(cid, NPCRuntime())
            rt.mood = u.mood or rt.mood
            rt.stance_toward_player = u.stance_toward_player or rt.stance_toward_player


def arc_complete(game: GameState) -> bool:
    ms = game.arc.milestones
    return bool(ms) and all(
        game.milestone_status.get(m.id) in (MilestoneStatus.REACHED, MilestoneStatus.ABANDONED)
        for m in ms
    )


def _item_words(name: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9']+", name.lower()) if w not in _ITEM_FILLER}


def _same_item(a: str, b: str) -> float:
    """How alike two carried-item names are: 1.0 identical, 0 unrelated (share of the shorter's content words)."""
    if a.strip().lower() == b.strip().lower():
        return 1.0
    x, y = _item_words(a), _item_words(b)
    return len(x & y) / min(len(x), len(y)) if x and y else 0.0


def find_item(items: list[CarriedItem], name: str) -> CarriedItem | None:
    """The carried item ``name`` refers to: the most alike one, if alike enough ("a refuel chit for an unpaid berth"
    is "the refuel chit for the berth she has not yet paid")."""
    best = max(items, key=lambda i: _same_item(i.name, name), default=None)
    return best if best and _same_item(best.name, name) >= ITEM_OVERLAP else None


def carry(game: GameState, item: CarriedItem, *, assumed: bool = False) -> str:
    """Add ``item`` to the inventory, replacing the same item in an older wording or state (an assumed item the
    player now has becomes confirmed); returns a change note. ``assumed``: the opening only implied it."""
    item = CarriedItem(name=item.name.strip(), concealed=item.concealed, assumed=assumed)
    if not item.name:
        return ""
    marks = (" (hidden)" if item.concealed else "") + (" (assumed)" if assumed else "")
    old = find_item(game.inventory, item.name)
    if old is None:
        game.inventory.append(item)
        return f"+ carried: {item.name}{marks}"
    if old == item:
        return ""
    game.inventory[game.inventory.index(old)] = item
    if old.assumed and not assumed and old.name == item.name:
        return f"✓ carried: {item.name} (confirmed)"
    return f"~ carried: {old.name} → {item.name}{marks}"
