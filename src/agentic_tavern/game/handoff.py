"""TASK-120: a person the player added (``/add-character``) is handed on to the story.

- **The plan's entry** (TASK-120.1): at a close with someone waiting, the next chapter's plan gives each of the
  ``ENTRIES_AT_A_CLOSE`` longest waiting a way in (``PlannedEntry``), checked here (``plan_problems``) and kept in
  ``GameWorld.planned_entries``. A person may be held one close, with a reason; one held at the last close is not held
  again.
- **Who is due** (TASK-120.2): a waiting person whose entry's milestone is the current one or done, or, with no entry
  in the chapter's plan, who has waited ``DUE_WAIT_TURNS`` turns in the chapter. The director is shown them apart
  until a chosen beat plays their way in (``plays_entry``); after ``DUE_PASSES`` calls that passed them over, its
  choice is checked (``director_problems``). Never while the player is in the middle of a decision put to them.
- **The player's asking** (TASK-120.3): an input that names a waiting person (``asked_after``) brings in the
  director, and the adjudicator is shown where that person is.

EXP-125.F3: of five closes with a person waiting, one plan took them up; the director, shown them on every call,
weighed SOLSTICE's Haruto five times and chose another beat each time; The Orison's Teodor was denied on the player's
ask against his record. No mark is kept but the plan's entries and three counters on the person (``NPCRuntime``)."""

from typing import TYPE_CHECKING

from .enums import OPEN_MILESTONES, ArcState, MilestoneStatus
from .ids import resolve, resolve_one, waiting_ids
from .unseen_cast import names
from .world import climax_resolved, held

if TYPE_CHECKING:
    from collections.abc import Collection

    from .llm_schemas import ChapterPlan, DirectorTurn, PlannedEntry
    from .state import GameState

ENTRIES_AT_A_CLOSE = (
    2  # the waiting people a close's plan must give a way in, the longest waiting first
)
DUE_WAIT_TURNS = (
    15  # a waiting person no plan of the chapter names is due after this many turns in it
)
DUE_PASSES = 3  # the director's calls that may pass a due person over before its choice is checked


def waiting_order(game: GameState) -> list[str]:
    """The people waiting to come in (``ids.waiting_ids``), the longest waiting first."""
    waiting = waiting_ids(game)
    order = [c.id for c in game.extras if c.id in waiting]
    return sorted(order, key=lambda cid: game.npc_state[cid].added_turn)


def name(game: GameState, cid: str) -> str:
    return next((c.name for c in game.extras if c.id == cid), cid)


# --- the plan's entry (TASK-120.1) ----------------------------------------------------------------------------------


def to_plan(game: GameState) -> list[str]:
    """The waiting people the plan made at this close must give a way in (or hold)."""
    return waiting_order(game)[:ENTRIES_AT_A_CLOSE]


def held_at_last_close(game: GameState, cid: str) -> bool:
    """The plan that made the chapter now ending held them (at a close, ``game.chapter`` is the ended chapter)."""
    return game.npc_state[cid].entry_held_chapter == game.chapter


def _entry_of(game: GameState, entries: list[PlannedEntry], cid: str) -> PlannedEntry | None:
    return next(
        (e for e in entries if resolve_one(game, e.character_id, allow_player=False) == cid), None
    )


def milestone_ids(game: GameState, plan: ChapterPlan, chapter: int) -> list[str]:
    """The ids the plan's milestones are given at the close (``story.apply_chapter``): their own, unless it is empty
    or taken, else 'c<chapter>m<n>'. A planner that leaves them empty (Gemma, rung 2) still writes the entry's
    milestone as 'c3m2'."""
    taken, out = set(game.milestone_status), []
    for i, m in enumerate(plan.arc.milestones, 1):
        mid = m.id if m.id and m.id not in taken else f"c{chapter}m{i}"
        taken.add(mid)
        out.append(mid)
    return out


def _milestone_index(game: GameState, plan: ChapterPlan, mid: str, chapter: int) -> int | None:
    """The place in the plan's arc of the milestone an entry names: by its id as written, the id it is given at the
    close, or its title."""
    key = mid.strip().lower()
    if not key:
        return None
    given = milestone_ids(game, plan, chapter)
    for i, m in enumerate(plan.arc.milestones):
        if key in (m.id.strip().lower(), given[i].lower(), m.title.strip().lower()):
            return i
    return None


def plan_problems(game: GameState, plan: ChapterPlan) -> list[str]:
    """Each waiting person the plan must take up and does not: no entry, a hold at a second close running, no way in,
    or a milestone the new arc does not have. Shown back once, as the plan's other checks."""
    out = []
    for cid in to_plan(game):
        who = f"{name(game, cid)} ({cid})"
        e = _entry_of(game, plan.entries, cid)
        if e is None:
            out.append(
                f"{who} is waiting to come in and entries gives them no way in: give one (way_in, milestone_id, "
                "why_now), or hold them for this chapter with the reason."
            )
        elif e.held.strip():
            if held_at_last_close(game, cid):
                out.append(
                    f"{who} was held at the last close and is not held again: give their way in."
                )
        elif not e.way_in.strip():
            out.append(f"{who}'s entry has no way_in: say how they come in.")
        elif _milestone_index(game, plan, e.milestone_id, game.chapter + 1) is None:
            ids = ", ".join(milestone_ids(game, plan, game.chapter + 1))
            out.append(
                f"{who}'s entry names the milestone '{e.milestone_id}', which is not one of the new arc's ({ids}): "
                "give the id of the milestone it comes with or before."
            )
    return out


def entry_milestones(game: GameState, plan: ChapterPlan) -> dict[str, int]:
    """Each waiting person's entry's milestone by its place in the arc, read before ``apply_chapter`` gives the
    milestones their ids."""
    out = {}
    for cid in waiting_order(game):
        e = _entry_of(game, plan.entries, cid)
        if (
            e is not None
            and not e.held.strip()
            and (i := _milestone_index(game, plan, e.milestone_id, game.chapter)) is not None
        ):
            out[cid] = i
    return out


def keep_entries(game: GameState, plan: ChapterPlan, places: dict[str, int]) -> list[str]:
    """The plan's entries for the people waiting, kept for the new chapter (``game.chapter`` is its number now), each
    naming its milestone by the id it was given; a hold is marked on the person. Returns the step's summary parts."""
    kept, out = [], []
    for cid in waiting_order(game):
        e = _entry_of(game, plan.entries, cid)
        if e is None:
            continue
        e = e.model_copy(update={"character_id": cid})
        if e.held.strip():
            game.npc_state[cid].entry_held_chapter = game.chapter
            out.append(f"{name(game, cid)} held: {e.held.strip()}")
        elif cid in places:
            e.milestone_id = game.arc.milestones[places[cid]].id
            out.append(f"{name(game, cid)} comes in with {e.milestone_id}")
        kept.append(e)
    game.planned_entries = kept
    return out


# --- who is due (TASK-120.2) ----------------------------------------------------------------------------------------


def planned(game: GameState, cid: str) -> PlannedEntry | None:
    """The chapter plan's way in for ``cid`` (None: none, or held)."""
    return next(
        (e for e in game.planned_entries if e.character_id == cid and not e.held.strip()), None
    )


def _milestone_come(game: GameState, mid: str) -> bool:
    """The milestone is the current one (the first open, or marked active) or done, or no longer in the arc."""
    open_ids = [
        m.id
        for m in game.arc.milestones
        if game.milestone_status.get(m.id, MilestoneStatus.PENDING) in OPEN_MILESTONES
    ]
    return (
        mid not in open_ids
        or open_ids.index(mid) == 0
        or game.milestone_status.get(mid) == MilestoneStatus.ACTIVE
    )


def is_due(game: GameState, cid: str) -> bool:
    """A waiting person's time has come: their entry's milestone is the current one or done, or no plan of the
    chapter names them (not held) and they have waited ``DUE_WAIT_TURNS`` turns in it. Not once a beat of the chapter
    has played their way in."""
    rt = game.npc_state[cid]
    if rt.entry_played_turn >= game.chapter_start_turn:
        return False
    if (e := planned(game, cid)) is not None:
        return _milestone_come(game, e.milestone_id)
    if rt.entry_held_chapter == game.chapter:
        return False
    return waited(game, cid) >= DUE_WAIT_TURNS


def waited(game: GameState, cid: str) -> int:
    """The turns played in the chapter since ``cid`` was added (or since it opened), this one not counted: added
    at T23 with no entry, they have waited 15 turns at T39."""
    return game.turn - 1 - max(game.npc_state[cid].added_turn, game.chapter_start_turn)


def due_ids(game: GameState) -> list[str]:
    return [cid for cid in waiting_order(game) if is_due(game, cid)]


def quiet_ids(game: GameState, asked: Collection[str] = ()) -> set[str]:
    """TASK-120.4: the waiting people kept out of the planners' sight for the rest of the scene they were added in,
    so the story does not bring them in at once: added since the scene began, not asked after this turn, not due.
    Never at a close (the next chapter's plan gives them their way in). TASK-120's rung 1: on the turn after the add,
    at SOLSTICE T24, the director chose a message from Haruto in 1 of 3 samples."""
    if game.arc_state == ArcState.AWAITING_CHOICE:
        return set()
    return {
        cid
        for cid in waiting_order(game)
        if game.npc_state[cid].added_turn >= game.scene_start_turn
        and cid not in asked
        and not is_due(game, cid)
    }


def passes(game: GameState, cid: str) -> int:
    """The director's calls in this chapter that passed ``cid`` over while due."""
    return sum(t >= game.chapter_start_turn for t in game.npc_state[cid].entry_passed)


def deciding(game: GameState) -> bool:
    """The player is in the middle of a decision put to them: the finale's question is put and open, or a moment is
    held for them (TASK-020). A due entry may wait then, and nothing is counted or checked."""
    return held(game) or (
        game.arc_state == ArcState.FINALE and game.finale_staged and not climax_resolved(game)
    )


def overdue(game: GameState, due: list[str]) -> list[str]:
    """The due people the director has passed over ``DUE_PASSES`` times: its choice now brings them in."""
    if deciding(game):
        return []
    return [cid for cid in due if passes(game, cid) >= DUE_PASSES]


def plays_entry(game: GameState, d: DirectorTurn, cid: str) -> bool:
    """The chosen beat enters ``cid``, puts them on the line (TASK-122) or names them (word from them, what they have
    been doing)."""
    if cid in resolve(game, d.enter_character_ids, allow_player=False):
        return True
    if any(resolve_one(game, o.character_id, allow_player=False) == cid for o in d.on_line):
        return True
    if not d.candidates:
        return False
    chosen = d.candidates[max(0, min(d.chosen_index, len(d.candidates) - 1))]
    return names(chosen.description, name(game, cid))


def director_problems(game: GameState, d: DirectorTurn, late: list[str]) -> list[str]:
    """Each overdue person the chosen beat neither brings in nor has send word."""
    return [
        f"{name(game, cid)} ({cid}) is due to come in and has been passed over on {passes(game, cid)} calls: the "
        "beat you choose brings them in (enter_character_ids, or on_line when they are heard from where they are) or "
        "has word from them reach the scene (its description "
        "names them), in the lightest form their way in allows."
        for cid in late
        if not plays_entry(game, d, cid)
    ]


def after_director(
    game: GameState, d: DirectorTurn, due: list[str], *, deciding_then: bool
) -> None:
    """Mark each due person's entry played, or the call as one that passed them over (not while the player was in
    the middle of a decision)."""
    for cid in due:
        rt = game.npc_state[cid]
        if plays_entry(game, d, cid):
            rt.entry_played_turn = game.turn
        elif not deciding_then:
            rt.entry_passed = [*rt.entry_passed, game.turn]


# --- the player's asking (TASK-120.3) -------------------------------------------------------------------------------


def asked_after(game: GameState, text: str) -> list[str]:
    """The waiting people the player's input names (by a word of their name, as ``unseen_cast.names``)."""
    if not text.strip():
        return []
    return [cid for cid in waiting_order(game) if names(text, name(game, cid))]
