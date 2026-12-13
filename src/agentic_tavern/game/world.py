"""Changes to the story world that several stages make: threads, the arc's milestones, NPC moods, carried items."""

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

from agentic_tavern.models import MilestoneWeight

from . import card_calendar as cal
from .entities import add, clean_name, get, key, next_id, touch
from .enums import ArcState, EntityKind, Materiality, MilestoneStatus, OOCRequest, ThreadStatus
from .ids import resolve, resolve_one
from .llm_schemas import CarriedItem
from .state import NPCRuntime, PendingRecord

if TYPE_CHECKING:
    from collections.abc import Iterable

    from agentic_tavern.models import Milestone, Thread

    from .llm_schemas import MilestoneUpdate, NPCUpdate, PlayerAction
    from .state import GameState

DONE_MILESTONES = (MilestoneStatus.REACHED, MilestoneStatus.ABANDONED)
MIN_ARC_WITH_CLIMAX = (
    2  # an arc this long or longer ends in a climax milestone that the finale stages
)
# chapter budget (``[game] chapter_turns``; devel/docs/experiments/0.4.x-chapter-pacing.md)
BUDGET_GRACE = 0.25  # no "behind" call in the first quarter of the budget
BEHIND_MARGIN = 0.25  # behind: the budget used exceeds the milestones done by this share
BUDGET_FINALE = 2  # at this many times the budget the chapter goes to its finale
STALE_ACTIVE_TURNS = 6  # a milestone in view this long without being reached: land it or abandon it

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
        game.thread_moved[t.id] = game.turn
        added.append(t.id)
    return added


def apply_milestone_updates(game: GameState, updates: Iterable[MilestoneUpdate]) -> list[str]:
    """Apply milestone status changes; a later day's milestone never becomes active or reached before its day
    (TASK-034: the callers' checks and fixes keep such updates out; this holds it whatever comes)."""
    known = {m.id for m in game.arc.milestones}
    updates = list(updates)
    later = cal.later_updates(game, updates)
    progressed = []
    for u in updates:
        if u in later:
            continue
        if u.milestone_id in known and game.milestone_status.get(u.milestone_id) != u.status:
            game.milestone_status[u.milestone_id] = u.status
            if u.status in (MilestoneStatus.REACHED, MilestoneStatus.ACTIVE):
                progressed.append(u.milestone_id)
            if u.status == MilestoneStatus.ACTIVE:
                game.milestone_active_since[u.milestone_id] = game.turn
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


def climax(game: GameState) -> Milestone | None:
    """The arc's last milestone, its climax: the finale stages it. None for an arc of fewer than two."""
    ms = game.arc.milestones
    return ms[-1] if len(ms) >= MIN_ARC_WITH_CLIMAX else None


def _before_climax(game: GameState) -> list[Milestone]:
    ms = game.arc.milestones
    return ms[:-1] if len(ms) >= MIN_ARC_WITH_CLIMAX else ms


def required_milestones(game: GameState) -> list[Milestone]:
    """The milestones before the climax that the chapter needs: the main ones (TASK-020). A minor one may wait or
    lapse, so it never holds the finale back, never counts toward the budget and is never pressed as overdue
    (EXP-040.F1: a minor milestone pressed into a scene about something else, 3 of 3 and 2 of 3 on two forks, 1 of 3
    and 0 of 3 once weighted). An arc that marks none main (or a save from before weights) requires them all."""
    before = _before_climax(game)
    main = [m for m in before if m.weight == MilestoneWeight.MAIN]
    return main or before


def arc_progress(game: GameState) -> tuple[int, int]:
    """(required milestones before the climax that are reached or abandoned, required milestones before it)."""
    required = required_milestones(game)
    return sum(game.milestone_status.get(m.id) in DONE_MILESTONES for m in required), len(required)


def arc_complete(game: GameState, budget: int = 0) -> bool:
    """The finale can stage the climax: every required (main) milestone before it is reached or abandoned, and
    either the minor ones are too or the chapter has used its turn budget (``budget``; 0: no budget, the main ones
    suffice). A minor milestone is never pressed, but it has the chapter's time to happen of its own accord; it lapses
    when the budget is spent (TASK-020; EXP-041: with only the main ones waited for, a chapter with one main milestone
    reached its finale at chapter turn 10 and ended at 11).

    Until 0.4.1 the finale waited for every milestone, the climax included, which almost never came
    (devel/docs/experiments/0.4.x-chapter-pacing.md: 2 of 42 chapters reached their last milestone).
    """
    done, total = arc_progress(game)
    if not game.arc.milestones or done != total:
        return False
    minors_open = any(
        game.milestone_status.get(m.id) not in DONE_MILESTONES for m in _before_climax(game)
    )
    return not minors_open or not budget or chapter_turn(game) >= budget


def climax_resolved(game: GameState, updates: Iterable[MilestoneUpdate] = ()) -> bool:
    """The finale's question is answered: the climax is reached or abandoned, now or by ``updates`` (an answer not
    applied yet). An arc too short for a climax has none to wait for."""
    top = climax(game)
    if top is None:
        return True
    status = game.milestone_status.get(top.id)
    for u in updates:
        if u.milestone_id == top.id:
            status = u.status
    return status in DONE_MILESTONES


def player_moves_on(action: PlayerAction | None) -> bool:
    """The player leaves, changes the scene, or asks (out of character) to wrap it up or skip ahead: a jump in time
    or place this turn is theirs, not the narrator's."""
    return action is not None and (
        action.leaves_scene
        or action.materiality == Materiality.SCENE_CHANGE
        or action.ooc_request in CLOSING_REQUESTS
    )


def held(game: GameState) -> bool:
    """A standing wish holds the story: the player asked to slow down or stay with a moment, and has not moved on.
    While it holds, no pressure line presses the arc, the finale is neither entered nor pressed, and the scene is not
    cut for its length (TASK-020; EXP-040.F2: the finale's question was put in 6 of 6 samples beside the wish, in 0
    of 3 with the finale held)."""
    return bool(game.ooc_hold)


def releases_hold(game: GameState, action: PlayerAction | None) -> bool:
    """The player's input ends a standing hold: they say so, move the scene on, or ask for the chapter, the scene or
    the time to end. Only the player's input releases it, never the scene closing."""
    return held(game) and action is not None and (action.releases_hold or player_moves_on(action))


def may_restage(game: GameState, action: PlayerAction | None = None) -> bool:
    """The director may state the climax's completion condition anew: when it stages the finale, and again each time
    the player carries the question into a new scene (once per scene). A condition tied to what the player left
    behind otherwise stays open for good (devel/docs/experiments/0.4.x-chapter-pacing-live.md: 19 turns judged
    against a door the player had already talked open)."""
    if game.arc_state != ArcState.FINALE or climax(game) is None or climax_resolved(game):
        return False
    return (
        not game.finale_staged
        or player_moves_on(action)
        or game.scene_start_turn > max(game.climax_restaged_turn, game.finale_turn)
        # the player walked on within the scene: a condition tied to the last place went stale for 15 turns
        # (devel/docs/experiments/0.4.x-chapter-pacing-live.md, fourth run, Thistle ch. 2)
        or bool(game.climax_location and game.scene.place_id != game.climax_location)
    )


@dataclass(frozen=True)
class Question:
    """The finale's question as the player last heard it: the climax's condition and the answers it was put with."""

    condition: str
    answers: tuple[str, ...] = ()
    staging: bool = False  # TASK-111: the finale is first staged this turn; the director's beat words the question


def reads_answer(game: GameState) -> bool:
    """The finale's question is open and was put to the player before this turn: their input may answer it. A turn
    on which the player moves on is read too (the sixth finale run: The Orison ch. 2 refused and walked out in one
    input, and the re-frame for the move skipped the read)."""
    return (
        game.arc_state == ArcState.FINALE
        and game.finale_staged
        and climax(game) is not None
        and not climax_resolved(game)
        and game.climax_put_turn != game.turn
    )


def stages_question(game: GameState) -> bool:
    """The finale was entered on an earlier turn and its question is not staged yet: the director stages it this
    turn. The scene's prose may already have put the choice to the player, and their input may answer it (TASK-111;
    EXP-123: the answer read ran on 0 of 91 staging turns, and 8 of them lost an answer the story had asked for)."""
    return (
        game.arc_state == ArcState.FINALE
        and not game.finale_staged
        and climax(game) is not None
        and not climax_resolved(game)
        and 0 < game.finale_turn < game.turn
    )


def question_put(game: GameState) -> Question | None:
    """The question the player's input this turn may answer (``reads_answer``), as it stands before the director
    changes it this turn; None when there is none. TASK-013.2: a beat that changes the decision restages it this
    turn, but the player answered the question they had heard.

    TASK-111: on the turn the finale is first staged (``stages_question``) the question is marked ``staging``: the
    input is read only if the director does stage it, and against the question as its beat words it
    (``question_read``)."""
    top = climax(game)
    if top is None or not (reads_answer(game) or stages_question(game)):
        return None
    return Question(
        top.completion_condition, tuple(game.climax_answers), staging=not game.finale_staged
    )


def question_read(game: GameState, asked: Question | None) -> Question | None:
    """The question the player's input is read against this turn: ``asked``, or on the staging turn the question as
    the director staged it (None when its beat did not stage it). TASK-111, by replay of EXP-123's 91 staging turns:
    read against the climax as planned, 9 of the 74 inputs that answered nothing were read as a decision or a
    refusal; against the question as staged (``prompts.ANSWER_READ_STAGING_NOTE``), none in 128 reads."""
    if asked is None or not asked.staging:
        return asked
    top = climax(game)
    if top is None or not game.finale_staged or game.climax_put_turn != game.turn:
        return None
    return Question(top.completion_condition, tuple(game.climax_answers), staging=True)


QUESTION_CHANGED = 1 / 3  # a restated question with this share of its words new is a new decision
MIN_CHANGED_ANSWERS = 2  # a new decision in the same scene comes with this many answers


def question_changed(game: GameState, condition: str, answers: Iterable[str] = ()) -> bool:
    """A restated question is another decision than the one put: at least ``QUESTION_CHANGED`` of its content words
    (condition and answers) are not in the question as it stands. A copy, or the same question reworded a little, is
    not (EXP-032.R6, Katya ch. 2 on Gemma: the move at turn 47 copied the old question word for word)."""
    top = climax(game)
    if top is None or not condition.strip():
        return False
    new = _content_words(" ".join([condition, *answers]))
    old = _content_words(" ".join([top.completion_condition, *game.climax_answers]))
    return bool(new) and len(new - old) / len(new) >= QUESTION_CHANGED


def may_change_question(
    game: GameState, condition: str, answers: Iterable[str] = (), action: PlayerAction | None = None
) -> bool:
    """The director may restage the climax with ``condition``: where ``may_restage`` allows it, and, once the question
    has been put, in the same scene when the restated question is a new decision (TASK-013.2: Katya ch. 2's stakes
    beat had the Colonel demand the secrets instead, and the stored question stayed the boat for 12 turns)."""
    if not condition.strip():
        return False
    if may_restage(game, action):
        return True
    answers = [a for a in answers if a.strip()]
    return (
        game.arc_state == ArcState.FINALE
        and game.finale_staged
        and climax(game) is not None
        and not climax_resolved(game)
        and len(answers)
        >= MIN_CHANGED_ANSWERS  # a bare condition is goalposts moved, not a question put
        and question_changed(game, condition, answers)
    )


def _content_words(text: str) -> set[str]:
    return {
        w
        for w in re.findall(r"[a-z0-9']+", text.lower())
        if len(w) >= 3 and w not in _ITEM_FILLER  # noqa: PLR2004 - words of three letters or more
    }


def reset_finale(game: GameState) -> None:
    """The finale's clocks, for a finale that begins and for an arc that leaves it."""
    game.finale_ending, game.finale_staged = "", False
    game.climax_restaged_turn = game.climax_resolved_turn = game.climax_put_turn = 0
    game.climax_answers, game.climax_location = [], ""
    game.finale_reads = {}
    top = climax(game)
    if (
        game.arc_state == ArcState.FINALE
        and top
        and game.milestone_status.get(top.id) in DONE_MILESTONES
    ):
        # marked before the finale (planner_checks.fix_early_climax keeps that from happening since; older saves):
        # the finale stages it (0.4.x chapter-pacing-live, regression check: 2 of 6 finales began settled)
        game.milestone_status[top.id] = MilestoneStatus.ACTIVE


def time_is_players(action: PlayerAction | None) -> bool:
    """A jump in time this turn is the player's: they move on, or they choose to wait something out. In the finale
    this is how a deadline set in the fiction arrives (devel/docs/experiments/0.4.x-chapter-pacing-live.md: a dawn
    hours away never came in 15 turns, though the player twice chose to wait for it)."""
    return player_moves_on(action) or (action is not None and action.lets_time_pass)


# an out-of-character wish to slow the story down (there is no OOCRequest for it: the interpreter files it as a steer)
_SLOW_DOWN = re.compile(
    r"\bslow(?:ly|er)?\b|\btake (?:it|our|my|their|your|her|his) time\b|\bno rush\b|\bdon'?t rush\b"
    r"|\bnot so fast\b|\blet (?:it|this|the scene|the moment) breathe\b|\blinger\b|\bstay (?:here|a while|in th)"
    r"|\bdon'?t (?:end|wrap|move on|push|hurry)\b|\bnot (?:yet|leaving|ready to (?:leave|go|move on))\b",
    re.IGNORECASE,
)


def slows_down(action: PlayerAction | None) -> bool:
    """The player asked out of character to slow down or stay in the moment this turn: the chapter's turn budget
    does not push the beat (0.4.x-phase0-final-run.md, Leo g31b/c t23: a pacing retry turned "slow down" into
    leaving)."""
    return (
        action is not None
        and action.ooc_request not in CLOSING_REQUESTS
        and bool(_SLOW_DOWN.search(action.ooc_note))
    )


def chapter_end_offered(game: GameState) -> bool:
    """The finale's climax is settled and the scene plays on: the chapter's end is the player's to take, by the
    offer (``choose_chapter``), by leaving the scene or by letting time pass. The engine no longer closes the
    chapter itself (devel/docs/experiments/0.4.x-chapter-pacing-live.md: a close decided by the adjudicator was
    judged early in 5 of 9 chapters and could not come at all in one)."""
    return (
        game.arc_state == ArcState.FINALE and game.finale_staged and game.climax_resolved_turn > 0
    )


def chapter_turn(game: GameState) -> int:
    return game.turn - game.chapter_start_turn


def budget_progress(game: GameState) -> tuple[int, int]:
    """(milestones before the climax reached or abandoned, milestones before it), minor ones included: the chapter's
    progress against its turn budget. Only the main ones are required (``arc_progress``), but every one that happens
    is the story moving, so a chapter with one main milestone is not "behind" from its fifth turn (EXP-041.F5a:
    counted on the main one alone, the clock fired at chapter turn 5 and the director fixed eight beats on it)."""
    before = _before_climax(game)
    return sum(game.milestone_status.get(m.id) in DONE_MILESTONES for m in before), len(before)


def behind_budget(game: GameState, budget: int) -> bool:
    """The share of the chapter's turn budget used runs ahead of the share of milestones done (``budget_progress``),
    by a margin, while a main milestone is still open: with the main ones done nothing is pressed, and the finale
    waits for the minor ones or the budget (``arc_complete``)."""
    done, total = budget_progress(game)
    turns = chapter_turn(game)
    main_done, main_total = arc_progress(game)
    if not budget or not total or main_done == main_total or turns < budget * BUDGET_GRACE:
        return False
    if cal.active(
        game
    ) and all(  # TASK-034: what is open belongs to a later day: nothing to press today
        game.milestone_status.get(m.id) in DONE_MILESTONES
        for m in cal.due_milestones(game, required_milestones(game))
    ):
        return False
    return turns / budget - done / total >= BEHIND_MARGIN


def budget_spent(game: GameState, budget: int) -> bool:
    """The chapter has used its turn budget twice over: it goes to its finale whatever is left open."""
    return bool(budget) and chapter_turn(game) >= BUDGET_FINALE * budget


def stale_milestones(game: GameState) -> list[tuple[Milestone, int]]:
    """Required milestones before the climax that have been in view (active) for STALE_ACTIVE_TURNS or more:
    (milestone, turns active). A minor one in view is never overdue (``required_milestones``)."""
    out = []
    for m in required_milestones(game):
        since = game.milestone_active_since.get(m.id)
        if game.milestone_status.get(m.id) == MilestoneStatus.ACTIVE and since is not None:
            turns = game.turn - since
            if turns >= STALE_ACTIVE_TURNS:
                out.append((m, turns))
    return out


def _item_words(name: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9']+", name.lower()) if w not in _ITEM_FILLER}


def same_item(a: str, b: str) -> float:
    """How alike two carried-item names are: 1.0 identical, 0 unrelated (share of the shorter's content words)."""
    if a.strip().lower() == b.strip().lower():
        return 1.0
    x, y = _item_words(a), _item_words(b)
    return len(x & y) / min(len(x), len(y)) if x and y else 0.0


_ITEM_ID = re.compile(r"\s*\[?(i\d+)\]?(?![\w'])\W*", re.IGNORECASE)


def find_item(items: list[CarriedItem], ref: str) -> CarriedItem | None:
    """The carried item ``ref`` refers to: by its id ('i2', '[i2] a phone'), else the one with the most alike name,
    if alike enough ("a refuel chit for an unpaid berth" is "the refuel chit for the berth she has not yet paid")."""
    if m := _ITEM_ID.match(ref):
        by_id = next((i for i in items if i.id.lower() == m[1].lower()), None)
        if by_id is not None:
            return by_id
        ref = ref[m.end() :]
    best = max(items, key=lambda i: same_item(i.name, ref), default=None)
    return best if best and same_item(best.name, ref) >= ITEM_OVERLAP else None


def item_label(item: CarriedItem) -> str:
    """The item with its momentary state: 'a phone (in hand)'."""
    return f"{item.name} ({item.state})" if item.state else item.name


def _register_item(game: GameState, item: CarriedItem) -> None:
    """What the player carries is in the registry under the id it has; a new name keeps the old one as an alias."""
    e = get(game, item.id)
    if e is None:
        add(game, EntityKind.ITEM, item.name, eid=item.id)
    elif e.kind == EntityKind.ITEM:
        new = clean_name(game, item.name) or e.name  # TASK-043.2: no id in a name
        if key(new) != key(e.name) and e.name not in e.aliases:
            e.aliases.append(e.name)
        e.name = new
        touch(game, e.id)


def carry(game: GameState, item: CarriedItem, *, assumed: bool = False) -> str:
    """Add ``item`` to the inventory, or replace the carried item it names by id (or, failing that, by an alike name:
    the same item in an older wording); an assumed item the player now has becomes confirmed. Returns a change note.
    ``assumed``: the opening only implied it."""
    name, state = item.name.strip(), item.state.strip()
    old = find_item(game.inventory, item.id) if item.id.strip() else None
    # TASK-037.3: a thing of the registry the player does not carry (one taken from a place) keeps its id
    taken = (
        get(game, item.id.strip().strip("[]").lower()) if item.id.strip() and old is None else None
    )
    if taken is not None and taken.kind != EntityKind.ITEM:
        taken = None
    if old is None and name:
        old = find_item(
            game.inventory, name
        )  # a carried item of that name is the one meant, never a second
    if old is not None:
        taken = None
    if old is None and not name:
        if taken is None:
            return ""
        name = taken.name
    new = CarriedItem(
        # a new id is one no item ever had: a thing put down keeps its id in the registry (TASK-035.8)
        id=old.id if old and old.id else (taken.id if taken else next_id(game, EntityKind.ITEM)),
        name=name or (old.name if old else ""),
        state=state,
        concealed=item.concealed,
        assumed=assumed,
    )
    marks = (" (hidden)" if new.concealed else "") + (" (assumed)" if assumed else "")
    _register_item(game, new)
    if old is None:
        game.inventory.append(new)
        return f"+ carried: {item_label(new)}{marks}"
    if old == new:
        return ""
    game.inventory[game.inventory.index(old)] = new
    if old.assumed and not assumed and old.name == new.name and old.state == new.state:
        return f"✓ carried: {item_label(new)} (confirmed)"
    return f"~ carried: {item_label(old)} → {item_label(new)}{marks}"


# a state of holding goes with the player when they move (TASK-004.4, EXP-034.F3): "in hand", "under her arm", "held
# to his ear", "worn"; a state of being put somewhere ("open on the desk") stays behind
_HOLDING = re.compile(
    r"\b(?:hands?|held|holds?|holding|grip(?:ped|s)?|clutch(?:ed|es|ing)?|clasp(?:ed|s)?|arms?|carr(?:y|ied|ying)|"
    r"worn|wear(?:s|ing)?|shoulder|lap|ears?|fingers?|fist|palm)\b",
    re.IGNORECASE,
)


def holding(state: str) -> bool:
    """The item's state is one of the player holding or wearing it."""
    return bool(_HOLDING.search(state))


def settle_items(game: GameState, *, keep_held: bool = False) -> str:
    """Put away what the player held a moment ago: clears every item's state, or with ``keep_held`` (a move or a new
    scene with no time let pass) every state but one of holding it, which goes with the player (TASK-004.4). Returns a
    change note."""
    settled = [i for i in game.inventory if i.state and not (keep_held and holding(i.state))]
    for i in settled:
        i.state = ""
    return f"carried items put away: {'; '.join(i.name for i in settled)}" if settled else ""


# --- TASK-004: the player's open acts ---
PENDING_TURNS = 4  # an open act lapses this many turns after it was put


def open_acts(game: GameState, *, before: int | None = None) -> list[PendingRecord]:
    """The player's open acts still in time; ``before``: only those put before that turn."""
    return [
        a
        for a in game.pending_acts
        if game.turn - a.turn < PENDING_TURNS and (before is None or a.turn < before)
    ]


def set_pending(game: GameState, action: PlayerAction) -> None:
    """The interpreter's list of open acts becomes the state's: an act already open keeps the turn it was put, a new
    one gets this turn, one past ``PENDING_TURNS`` lapses."""
    since = {a.act.strip().casefold(): a.turn for a in game.pending_acts}
    acts = [
        PendingRecord(
            act=a.act.strip(),
            kind=a.kind,
            condition=a.condition.strip(),
            turn=since.get(a.act.strip().casefold(), game.turn),
        )
        for a in action.pending_acts
        if a.act.strip()
    ]
    game.pending_acts = [a for a in acts if game.turn - a.turn < PENDING_TURNS]
