"""Commit: apply the adjudicated beat to the state (ledger and who knows what, the scene, threads, milestones, NPC
state, pacing, the arc state machine). It runs before the writer, so a writer failure never loses the turn's state."""

import re
from typing import TYPE_CHECKING

from agentic_tavern import nlp
from agentic_tavern.game import card_calendar as cal
from agentic_tavern.game import gauges as G
from agentic_tavern.game import places as PL
from agentic_tavern.game import prompts as P
from agentic_tavern.game import scene_clock as SC
from agentic_tavern.game.entities import find, key, label, merge, place_of, set_place
from agentic_tavern.game.enums import (
    OPEN_MILESTONES,
    ArcState,
    BeatKind,
    BeatStatus,
    Elapsed,
    EntityKind,
    EventScope,
    EventSource,
    MilestoneStatus,
    OOCRequest,
    StepKind,
    ThreadStatus,
)
from agentic_tavern.game.ids import cast as cast_of
from agentic_tavern.game.ids import is_adhoc, register_all, resolve, resolve_one
from agentic_tavern.game.prose_checks import proper_nouns
from agentic_tavern.game.record_lane import queue_scene, queue_turn
from agentic_tavern.game.state import EventRecord, NPCRuntime
from agentic_tavern.game.steps import CommitStep
from agentic_tavern.game.transcript import audience, step
from agentic_tavern.game.world import (
    CLOSING_REQUESTS,
    apply_milestone_updates,
    apply_npc_updates,
    arc_complete,
    budget_spent,
    carry,
    climax,
    climax_resolved,
    find_item,
    held,
    holding,
    reset_finale,
    settle_items,
)
from agentic_tavern.models import PLAYER_ID

if TYPE_CHECKING:
    from agentic_tavern.game.context import TurnContext
    from agentic_tavern.game.llm_schemas import ActorProposal, Adjudication, PlayerAction
    from agentic_tavern.game.state import GameState

    from . import Turn


async def speech_names(
    ctx: TurnContext, action: PlayerAction
) -> tuple[dict[str, list[str]] | None, dict]:
    """[nlp] names: NER over the player's speech, by utterance (None if the model cannot run: the heuristic)."""
    out: dict[str, list[str]] = {}
    trace: dict = {}
    for words in {action.speech.strip(), action.private_speech.strip()} - {""}:
        found, ms = await nlp.run(nlp.names, ctx.nlp, words)
        if found is None:
            return None, {"error": "model unavailable"}
        out[words] = found
        trace[words[:80]] = {"names": found, "ms": ms}
    return out, trace


def not_cast(names: list[str], cast: list[str]) -> list[str]:
    """Names that are not (made only of words of) the cast's or the player's names."""
    words = {w.lower() for c in cast for w in re.findall(r"[\w'-]+", c)}
    return [n for n in names if not all(w.lower() in words for w in re.findall(r"[\w'-]+", n))]


def _unrecorded_speech(
    game: GameState,
    action: PlayerAction,
    res: Adjudication,
    names: dict[str, list[str]] | None = None,
) -> list[tuple[str, list[str]]]:
    """The player's words that name something (a person, a place, a thing they coined) no accepted event mentions,
    with who heard them. The adjudicator should record such facts; this is the backstop that keeps the names."""
    recorded = " ".join(ev.description for ev in res.accepted_events).lower()
    cast = [c.name for c in cast_of(game)] + [game.player.name]
    private = action.private_speech.strip()
    speech = action.speech.strip()
    if private and private in speech:  # the interpreter copied the whisper into speech as well
        speech = ""
    out = []
    for words, heard in (
        (speech, audience(game)),
        (private, [*action.private_to_ids, PLAYER_ID]),
    ):
        # NER adds what the regex misses (a one-word name opening a sentence) but misses coined names the regex keeps
        # ("the Ashwren Page"; 0.3.1 + NLP long games), so it only ever adds to the regex
        found = proper_nouns(words, exclude=cast)
        if names is not None and words in names:
            found = list(dict.fromkeys([*not_cast(names[words], cast), *found]))
        if any(not re.search(rf"(?<!\w){re.escape(n.lower())}(?!\w)", recorded) for n in found):
            out.append((words, heard))
    return out


def _answers_whisper(actors: list[str], witnesses: list[str], hearers: set[str]) -> bool:
    """An event by someone the player whispered to this turn, which the player knows of: what may be an answer to the
    whisper (TASK-058.4). ``hearers``: the whisper's (empty: no whisper this turn)."""
    return (
        bool(hearers)
        and bool(actors)
        and actors[0] in hearers - {PLAYER_ID}
        and PLAYER_ID in {*actors, *witnesses}
    )


def _fact_key(text: str) -> str:
    """A reveal's fact as the adjudicator's rejection of it is matched: case, spacing and punctuation aside."""
    return " ".join(re.sub(r"[^\w\s]", " ", text.casefold()).split())


def commit(
    game: GameState,
    proposals: dict[str, ActorProposal],
    res: Adjudication,
    action: PlayerAction | None = None,
    names: dict[str, list[str]] | None = None,
    chapter_turns: int = 0,
) -> CommitStep:
    """Apply an adjudicated beat to the state. ``action`` is the player's interpreted input (None: a beat without one).

    ``names``: the names in the player's speech found by NER (``[nlp] names``), by utterance; None: the heuristic.
    ``chapter_turns``: the chapter's turn budget (``[game] chapter_turns``; 0: none).
    """
    ooc = action.ooc_request if action else OOCRequest.NONE
    # people this beat brings in get ids of their own before anything below resolves names (never a card id)
    introduced = register_all(game, res.new_people)
    chars = P.characters(game)
    if (
        ooc in CLOSING_REQUESTS and not res.scene_closed
    ):  # the player asked for it: not the adjudicator's call
        res.scene_closed = True
        res.scene_summary = res.scene_summary or res.turn_summary
    present = set(game.scene.present_character_ids) | {PLAYER_ID}
    counter = 0
    added: list[str] = []

    def add_event(
        description: str,
        actors: list[str],
        witnesses: list[str],
        *,
        public: bool,
        source: EventSource,
        scope: EventScope = EventScope.PHYSICAL,
    ) -> None:
        nonlocal counter
        counter += 1
        rec = EventRecord(
            id=f"T{game.turn}.{counter}",
            turn=game.turn,
            scene=game.scene_index,
            location=game.scene.location,
            place_id=game.scene.place_id,
            actor_ids=actors,
            description=description,
            witness_ids=witnesses,
            public=public,
            source=source,
            scope=EventScope.PHYSICAL
            if public
            else scope,  # no one chooses the audience of a public event
        )
        game.ledger.append(rec)
        for cid in {*witnesses, *actors}:
            game.knowledge.setdefault(cid, []).append(rec.id)
        conf = ", in confidence" if rec.scope == EventScope.CONFIDENTIAL else ""
        added.append(
            f"{rec.id} [{source}{conf}] {description} — known by {', '.join(P.name_of(game, w) for w in sorted({*witnesses, *actors}))}"
        )

    # ids a planner named that nothing resolves: refused at the check and retried (planner_checks.unknown_id_problems);
    # what is still unresolved after the retry is left out and said here, never dropped without a word (TASK-035.4)
    unknown: list[str] = []

    def known(raws: list[str], *, allow_player: bool = True) -> list[str]:
        out = resolve(game, raws, allow_player=allow_player)
        unknown.extend(
            r
            for r in raws
            if r.strip() and resolve_one(game, r, allow_player=True) is None and r not in unknown
        )
        return out

    # TASK-058: who heard the player's whisper this turn (empty: no whisper). Its exchange is confidential in code
    hearers = (
        {*resolve(game, action.private_to_ids), PLAYER_ID}
        if action and action.private_speech.strip()
        else set()
    )
    for ev in res.accepted_events:
        actors = known(ev.actor_ids)
        witnesses = known(ev.witness_ids)
        public = ev.public
        if public and not witnesses:  # explicit witness lists win: people may have left mid-beat
            witnesses = sorted(present)
        if actors == [PLAYER_ID]:
            source = EventSource.PLAYER
        elif actors and all(a in chars for a in actors):
            source = EventSource.NPC
        else:
            source = EventSource.GM
        scope = ev.scope
        if hearers and PLAYER_ID in actors and {*actors, *witnesses} == hearers:
            scope = (
                EventScope.CONFIDENTIAL
            )  # the player's whisper, to those the interpreter says heard it
        elif _answers_whisper(actors, witnesses, hearers) and scope == EventScope.CONFIDENTIAL:
            # TASK-058.4: an answer to the player's whisper, given in confidence, stays within the whisper's hearers
            # even where the event was recorded wider (step 0: five such answers recorded public)
            witnesses, public = sorted(hearers), False
        add_event(ev.description, actors, witnesses, public=public, source=source, scope=scope)

    # TASK-036: the gauges this beat moves, each caused by one of the accepted events just recorded (T<turn>.<n>)
    # TASK-045: first the floors this beat played (the floor that stood while it was played), then the changes
    gauges = G.apply_played(game, res.floor_played, res.accepted_events)
    gauges += G.apply(game, res.gauge_changes, res.accepted_events)

    whisper = action.private_speech.strip() if action else ""
    for words, heard in _unrecorded_speech(game, action, res, names) if action else []:
        add_event(
            f'{game.player.name} said: "{words}"',
            [PLAYER_ID],
            heard,
            public=heard == audience(game),
            source=EventSource.PLAYER,
            scope=EventScope.CONFIDENTIAL if words == whisper else EventScope.PHYSICAL,
        )

    rejected_reveals = {_fact_key(f) for f in res.rejected_reveals if f.strip()}
    confidential_reveals = {_fact_key(f) for f in res.confidential_reveals if f.strip()}
    reveals = []
    for cid, p in proposals.items():
        for rv in p.reveals:
            if _fact_key(rv.fact) in rejected_reveals:
                continue  # rejected itself; a rejection of the NPC's other proposals leaves it in (TASK-028)
            recipients = resolve(game, rv.recipient_ids)
            if rv.fact and recipients:
                add_event(
                    f"{chars[cid].name} revealed: {rv.fact}",
                    [cid],
                    recipients,
                    public=False,
                    source=EventSource.REVEAL,
                    # TASK-058: most reveals are said openly to the room (step 0: 10 of 46 in confidence)
                    scope=EventScope.CONFIDENTIAL
                    if _fact_key(rv.fact) in confidential_reveals
                    else EventScope.PHYSICAL,
                )
                reveals.append(rv.fact)

    scene_changes = []
    su = res.scene_update
    present_before = set(game.scene.present_character_ids)
    carried_before = [i.model_dump() for i in game.inventory]
    # TASK-034: the calendar's events this beat played belong to today, before the day can turn
    played = cal.mark_played(game, res.calendar_played)
    calendar = [f"played: {', '.join(played)}"] if played else []
    # a place or thing the adjudicator says is a listed one is merged into it first, so its ids resolve below
    for sa in res.same_as:
        note = merge(
            game, sa.id.strip().strip("[]").lower(), sa.same_as.strip().strip("[]").lower()
        )
        scene_changes.append(
            f"same: {note}" if note else f"same_as not taken: {sa.id} = {sa.same_as}"
        )
    # the place (TASK-035.5): a listed id, else the short name of a new place, which the registry matches exactly
    # (``entities.find``). A re-described place is the same place: no move, no cleared objects, no step of the clock
    place = ""
    if pid := su.place_id.strip():
        place = find(game, EntityKind.PLACE, pid) or ""
        if not place:
            unknown.append(pid)
    if not place and su.location.strip():
        place = place_of(game, su.location)
    came_from = game.scene.place_id
    moved = bool(place) and place != came_from
    new_place = False
    places: list[str] = []  # TASK-037: what changed in the places' records
    if moved:
        PL.arrive(
            game, came_from, entering=False
        )  # the turn the scene leaves it is played there too
        PL.leave(game, came_from)  # TASK-040.1: the clock's minute, for the time away on a return
        new_place = (p := PL.place(game, place)) is not None and p.visited_turn < 0
        if new_place and (inside := su.inside.strip()):
            parent = find(game, EntityKind.PLACE, inside) or ""
            if parent and parent != place and (note := PL.set_parent(game, place, parent)):
                places.append(note)
            elif not parent:
                unknown.append(inside)
        set_place(game, place)
        places += PL.enter(game, place, came_from)
        last = PL.arrive(game, place)
        scene_changes.append(f"location → {game.scene.location}")
        # leaving writes, entering restores (TASK-037.2): what was left in a known place is there again
        game.scene.notable_objects = []
        PL.sync(game)
        if last >= 0:
            restored = game.scene.notable_objects
            scene_changes.append(
                f"back in a place last played at turn {last}"
                + (f"; objects restored: {'; '.join(restored)}" if restored else "")
            )
    else:
        PL.arrive(game, game.scene.place_id, entering=False)
    for w in su.ways:  # TASK-037.5: merged into what is known, never replaced
        to = find(game, EntityKind.PLACE, w.to) if w.to.strip() else None
        if to is None:
            if w.to.strip():
                unknown.append(w.to)
            continue
        if note := PL.link(game, game.scene.place_id, to, state=w.state, how=w.how):
            places.append(note)
    if (value := su.atmosphere.strip()) and value != game.scene.atmosphere:
        game.scene.atmosphere = value
        scene_changes.append(f"atmosphere → {value}")
    # TASK-042: every turn moves the clock on, by the beat's labelled step or the default of the player's input; the
    # label is rendered from it. A step of a while or more moves the time on for what the player holds
    step_taken, days, clock = SC.commit(game, res, action, moved=moved)
    if moved:
        PL.came_back(game)  # TASK-040.1: the time away, with the arrival's own step
    elapsed = step_taken.minutes >= SC.STEP_MINUTES[Elapsed.A_WHILE]
    if days and (turned := cal.turn_to(game, SC.of(game).first_day + SC.day(SC.of(game)))):
        kept = [eid for eid in played if game.calendar_played.get(eid) == game.turn]
        calendar = ([f"played: {', '.join(kept)}"] if kept else []) + [turned]
        if skipped := [eid for eid in played if eid not in kept]:
            calendar.append(f"passed over by the skip, still due: {', '.join(skipped)}")
    for cid in known(su.add_present_ids):
        if cid not in game.scene.present_character_ids:
            game.scene.present_character_ids.append(cid)
            scene_changes.append(f"+ {P.name_of(game, cid)}")
    for cid in known(su.remove_present_ids, allow_player=False):
        if cid in game.scene.present_character_ids:
            game.scene.present_character_ids.remove(cid)
            scene_changes.append(f"− {P.name_of(game, cid)}")  # noqa: RUF001 - deliberate minus sign in UI text
    # TASK-037.7: where each character was last in the scene. One left behind on a move stays where the scene was;
    # one who leaves while the scene stays is gone to somewhere unknown
    for cid in present_before - set(game.scene.present_character_ids):
        if moved and came_from:
            game.last_seen[cid] = came_from
        else:
            game.last_seen.pop(cid, None)
    for cid in game.scene.present_character_ids:
        if cid != PLAYER_ID and game.scene.place_id:
            game.last_seen[cid] = game.scene.place_id
    # notable things belong to the place (TASK-037): a new complete list is what is here now, each thing by its id;
    # on a move into a known place the list was written before its things were shown, so it only adds to them
    objects = list(dict.fromkeys(o.strip() for o in su.objects if o.strip()))
    parted = {
        found.id for ref in su.player_loses if (found := find_item(game.inventory, ref)) is not None
    }
    # TASK-053.4: on a move, what someone going along took from the place left goes with the scene
    along = (
        PL.taken_along(game, came_from, {*game.scene.present_character_ids, PLAYER_ID})
        if moved and came_from
        else {}
    )
    before_objects = list(game.scene.notable_objects)
    if objects:
        places += PL.set_things(
            game,
            objects,
            arriving=moved and not new_place,
            put_down=parted,
            left=came_from if moved else "",
            along=set(along),
        )
    places += PL.go_along(game, along, came_from)
    if game.scene.notable_objects != before_objects:
        scene_changes.append(f"objects → {'; '.join(game.scene.notable_objects)}")
    # what the player carries goes with them, but what they held a moment ago is put away when the time moves on
    # (before this turn's changes, which may have them take something out again); on a move or a new scene only what
    # they do not hold is (TASK-004.4, EXP-034.F3: readers counted the rule as putting the player's things away)
    if (moved or elapsed) and (note := settle_items(game, keep_held=not elapsed)):
        scene_changes.append(note)
    # losses first, so "lose the old version + gain the new" replaces it, under the old version's id
    lost = []
    for item in su.player_loses:
        found = find_item(game.inventory, item)
        if found:
            game.inventory.remove(found)
            lost.append(found)
            scene_changes.append(f"− carried: {found.name}")  # noqa: RUF001 - deliberate minus sign in UI text
    for gained in su.player_gains:
        if not gained.id.strip() and (old := find_item(lost, gained.name)) is not None:
            lost.remove(old)
            scene_changes.pop(scene_changes.index(f"− carried: {old.name}"))  # noqa: RUF001 - as above
            game.inventory.append(old)
            gained.id = old.id
        # TASK-037.3: what the player takes leaves its place: by its id, or by the exact name of a thing here
        if (
            not gained.id.strip()
            # a carried item of that name is the one meant (the model lists held things among the scene's too)
            and find_item(game.inventory, gained.name) is None
        ) and (
            t := next(
                (
                    x
                    for x in PL.things(game, game.scene.place_id)
                    if key(x.name) == key(gained.name)
                ),
                None,
            )
        ):
            gained.id = t.id
        # TASK-061.3: else the one thing of the registry the name names, wherever it is (``PL.named``): a thing a list
        # left out, handed to the player reworded, keeps its id (EXP-088's compact, T5: 'Katya's powder compact' and
        # 'an open powder compact'). The name is registered and merged into it at once, as a list's line is
        # (``PL.joined``), so the ids after it are numbered as before and a recorded game replays onto them
        if (
            not gained.id.strip()
            and find_item(game.inventory, gained.name) is None
            and (t := PL.named(game, gained.name, game.scene.place_id)) is not None
            and PL.in_play(game, t)
        ):
            gained.id = PL.joined(game, gained.name, t).id
        tid = gained.id.strip().strip("[]").lower()
        if tid and (was := PL.where(game, tid)) not in (PL.CARRIED, PL.GONE, ""):
            PL.take(game, tid)
            places.append(f"taken from {label(game, was)}: [{tid}]")
        if note := carry(game, gained):
            scene_changes.append(note)
    # TASK-040: what time or the player's action did to things, by id with a reason; a carried thing only on a step
    # of an hour or more, or one the player held before this beat
    if su.time_changes:
        scene_changes += PL.time_changes(
            game,
            su.time_changes,
            long_step=step_taken.minutes >= SC.STEP_MINUTES[Elapsed.AN_HOUR],
            held_before={i["id"] for i in carried_before if holding(i.get("state") or "")},
        )
    # one home (TASK-037.3): what is carried is in no place; what the player parted with and put nowhere is gone
    for i in game.inventory:
        PL.take(game, i.id)
    for item in lost:
        if PL.where(game, item.id) == PL.GONE:
            PL.lose(game, item.id, f"the player parted with it at turn {game.turn}")
    PL.sync(game)
    if res.scene_closed and (note := settle_items(game, keep_held=not elapsed)):
        scene_changes.append(
            note
        )  # a new scene starts with nothing in hand but what the player holds

    thread_changes = []
    for u in res.thread_updates:
        if u.thread_id in game.thread_status and game.thread_status[u.thread_id] != u.status:
            game.thread_status[u.thread_id] = u.status
            thread_changes.append(
                f"{u.thread_id} → {u.status}" + (f" ({u.note})" if u.note else "")
            )
            if u.status in (ThreadStatus.ADVANCED, ThreadStatus.RESOLVED):
                game.last_advance_turn = game.last_arc_turn = game.turn
    before = dict(game.milestone_status)
    apply_milestone_updates(game, res.milestone_updates)
    milestone_changes = [
        f"{k} → {v}" for k, v in game.milestone_status.items() if before.get(k) != v
    ]

    stances = {cid: rt.stance_toward_player for cid, rt in game.npc_state.items()}
    apply_npc_updates(game, res.npc_updates)
    stance_changed = any(
        rt.stance_toward_player != stances.get(cid, rt.stance_toward_player)
        for cid, rt in game.npc_state.items()
    )
    for cid, p in proposals.items():
        rt = game.npc_state.setdefault(cid, NPCRuntime())
        rt.last_spoke_turn = game.turn
        rt.mood = p.mood or rt.mood
        rt.current_intent = p.intent or rt.current_intent
    # the turns each voiced newcomer acted or spoke in: enough of them promotes them to an actor (``promote``)
    voiced = {
        cid
        for ids in (
            *(ev.actor_ids for ev in res.accepted_events),
            *([m.who] for m in res.beat_sheet.moments),
        )
        for cid in resolve(game, ids, allow_player=False)
        if is_adhoc(chars[cid])
    }
    for cid in sorted(voiced):
        rt = game.npc_state.setdefault(cid, NPCRuntime())
        if game.turn not in rt.seen_turns:
            rt.seen_turns.append(game.turn)
        rt.last_spoke_turn = game.turn

    # pacing
    if res.turn_summary:
        game.turn_summaries[game.turn] = res.turn_summary
    game.beat_status = res.beat_status
    # progress the code can see, in place of the adjudicator's story_moved, which marked every turn (EXP-035.F2,
    # TASK-030): something revealed, a place or time changed, someone came or went or was met, the player gained or
    # lost something, a milestone or a thread moved, an NPC's stance toward the player changed, or a beat landed
    moved_on = bool(
        reveals
        or moved
        or elapsed
        or introduced
        or milestone_changes
        or thread_changes
        or stance_changed
        or present_before != set(game.scene.present_character_ids)
        or carried_before != [i.model_dump() for i in game.inventory]
    )
    if moved_on or (
        res.beat_status == BeatStatus.LANDED
        and game.current_beat
        and game.current_beat.kind != BeatKind.BREATHER
    ):
        game.last_advance_turn = game.turn

    closed = ""
    if res.scene_closed:
        closed = (
            res.scene_summary or f"Scene {game.scene_index + 1} ended at {game.scene.location}."
        )
        game.scene_summaries.append(closed)
        game.scene_index += 1
        game.scene_start_turn = game.turn
        SC.new_scene(game)
        game.force_director = True
        game.ooc_scene_notes = []  # remarks about the moment that just ended
        game.pending_acts = []  # TASK-004: what the player put in it lapses with it
        if ooc in (OOCRequest.END_SCENE, OOCRequest.SKIP_TIME):
            game.pending_ooc = CLOSING_REQUESTS[ooc]

    # arc state machine: active -> finale -> awaiting_choice (or straight to awaiting_choice at the player's request)
    arc = ""
    if ooc == OOCRequest.END_CHAPTER and game.arc_state in (ArcState.ACTIVE, ArcState.FINALE):
        game.arc_state = ArcState.AWAITING_CHOICE
        game.finale_ending = (
            res.finale_outcome.strip() or game.finale_ending or "closed at the player's request"
        )
        open_ms = [
            m.id
            for m in game.arc.milestones
            if game.milestone_status.get(m.id, MilestoneStatus.PENDING) in OPEN_MILESTONES
        ]
        arc = "the player ended the chapter → waiting for the player's choice" + (
            f" ({len(open_ms)} milestone(s) left open for the next chapter to re-evaluate)"
            if open_ms
            else ""
        )
    elif (
        game.arc_state == ArcState.ACTIVE
        and not held(game)  # the finale waits for a held moment to be let go (TASK-020)
        and not cal.waits_for_day(
            game, climax(game)
        )  # TASK-034: nor is a climax staged before its day
        and (arc_complete(game, chapter_turns) or budget_spent(game, chapter_turns))
    ):
        game.arc_state, game.force_director, game.finale_turn = ArcState.FINALE, True, game.turn
        reset_finale(game)
        arc = (
            "milestones before the climax done → finale"
            if arc_complete(game, chapter_turns)
            else f"chapter budget spent ({game.turn - game.chapter_start_turn} turns) → finale"
        )
    elif game.arc_state == ArcState.FINALE:
        # once the climax is resolved the chapter's end is the player's to take (world.chapter_end_offered): by the
        # offer (story.take_offer), or here, when the scene closes because they left it or let time pass
        # (planner_checks.fix_finale keeps it open otherwise). A scene that closes with the climax open (the player
        # walks to the next room) only moves the finale on (devel/docs/experiments/0.4.x-chapter-pacing-live.md: 7
        # of 11 chapters closed with the climax open, 3 of them on a narrator's skip)
        resolved = climax_resolved(game)
        if resolved and not game.finale_staged:
            # settled before a beat put it (TASK-013.1: only a beat that puts the question stages the finale): there
            # is nothing left to put, and the chapter's end is offered as for a staged one
            game.finale_staged = True
        if game.finale_staged and not game.climax_location:
            # where the question was put this turn: a move elsewhere lets the director re-frame it (may_restage)
            game.climax_location = game.scene.place_id
        if resolved and not game.climax_resolved_turn:
            game.climax_resolved_turn = game.turn
        if resolved and game.climax_resolved_turn == game.turn and res.finale_outcome.strip():
            game.finale_ending = res.finale_outcome.strip()
        if res.scene_closed and game.finale_staged and resolved:
            top = climax(game)
            game.finale_ending = game.finale_ending or (
                f"{top.title} ({game.milestone_status.get(top.id)})" if top else "the finale"
            )
            game.arc_state = ArcState.AWAITING_CHOICE
            arc = "finale scene closed → waiting for the player's choice"
        elif res.scene_closed and game.finale_staged:
            arc = "scene closed with the climax open → the finale goes on"

    return CommitStep(
        introduced=[f"{P.name_of(game, c)} ({c})" for c in introduced],
        events=added,
        reveals=reveals,
        scene=scene_changes,
        unknown_ids=unknown,
        threads=thread_changes,
        milestones=milestone_changes,
        beat=res.beat_status,
        scene_closed=closed,
        arc=arc,
        calendar=calendar,
        places=places,
        gauges=gauges,
        clock=clock,
    )


async def run(game: GameState, ctx: TurnContext, turn: Turn) -> None:
    async with step(game, StepKind.COMMIT) as st:
        names, names_trace = await speech_names(ctx, turn.action) if ctx.nlp.names else (None, {})
        changes = commit(
            game,
            turn.proposals,
            turn.res,
            turn.action,
            names=names,
            chapter_turns=ctx.game.chapter_turns,
        )
        changes.planned_exits = [P.name_of(game, c) for c in turn.exits]
        if (
            changes.scene_closed
        ):  # TASK-055: the closed scene's record work goes to the lane, after the prose
            queue_scene(game, ctx, game.scene_index - 1)
        queue_turn(
            game, ctx
        )  # TASK-056: this turn's facts, read after the prose and the continuity review
        changes.nlp_names = names_trace
        lines = changes.model_dump(exclude={"kind", "nlp_names"})
        st.summary = (
            "; ".join(f"{k}: {len(v) if isinstance(v, list) else v}" for k, v in lines.items() if v)
            or "no changes"
        )
        st.data = changes.model_dump()
