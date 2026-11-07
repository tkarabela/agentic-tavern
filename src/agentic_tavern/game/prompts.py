"""Prompts for the planner roles: Interpreter, Director, Actor, Adjudicator, Continuity editor, narration plans, Arc Planner.

Every builder takes only what that role is allowed to see; epistemic filtering happens here. The prose the
player reads is written by a separate writer model (see ``writer.py``) from the Adjudicator's beat sheet.

Prompt layout is cache-friendly (design doc §12), so a local planner server can reuse its KV cache:

- Every system prompt starts with the same SHARED CONTEXT (world, cast, player): static for the whole game and
  public, so every role may see it. A single-slot server reuses it across consecutive calls of different roles.
- Then the role's instructions (static per role; per character for actors), then the JSON schema (added in llm.py).
- User messages run from the most stable content (chapter arc, static NPC profiles, append-only histories) to the
  most volatile (scene, transcript, this turn's action), so a per-role cache matches as far as possible.
"""

import json
import math
import re
from typing import TYPE_CHECKING

from agentic_tavern.cards import render_macros
from agentic_tavern.config import GameSettings, NlpSettings, game_settings, nlp_settings
from agentic_tavern.models import PLAYER_ID, CharacterRecord
from agentic_tavern.prompts import player_profile_text

if TYPE_CHECKING:
    from collections.abc import Sequence

    from .models import ActorProposal, BeatSheet, Entry, EventRecord, GameState, PlayerAction

TRANSCRIPT_VERBATIM = (
    3  # turns of the current scene shown verbatim; older turns appear as one-line summaries
)
LEGACY_TRANSCRIPT_TURNS = 10  # older saves have no turn summaries
SCENE_SOFT_TURNS = 8  # after this many turns a scene should look for its exit
STORY_KINDS = ("player", "prose", "narration", "dialogue")
WHO_KNOWS_EVENTS = 15  # private events listed for the director and adjudicator
FLAT_PRESSURE_BEATS = 5  # this many medium beats in a row count as a flat curve
GREETING_CHARS = 4000  # an alternate opening's text shown to the opening plan
EVIDENCE_EVENTS = 3  # per proposing NPC: earlier player-established events shown to the adjudicator
# Summed idf of the words a proposal shares with an event: at least this much (a few rare words), and at least this
# share of the best event's score. A recalled fact stands well above the rest (0.3.1 + NLP games: 35 vs 17).
EVIDENCE_MIN_SCORE = 8.0
EVIDENCE_RELATIVE = 0.5
# A character saying it does not remember, or that the player never told it something. Listed only within its scene:
# carried on as memory, a (possibly mistaken) denial outlives the fact it denies (0.3.1 + NLP long games).
MEMORY_DENIAL = re.compile(
    r"\b(?:(?:does|did|do|can|could)(?: not|n't)|cannot) (?:remember|recall)\b"
    r"|\bnever (?:told|said|mentioned|named|gave|shared|spoke|heard)\b"
    r"|\bno (?:clear )?(?:memory|recollection)\b",
    re.IGNORECASE,
)
_WORD = re.compile(r"[A-Za-z][A-Za-z'-]{3,}")


def _json(data: object) -> str:
    return json.dumps(data, ensure_ascii=False, indent=1)


def characters(game: GameState) -> dict[str, CharacterRecord]:
    return {c.id: c for c in game.base.characters}


def name_of(game: GameState, cid: str) -> str:
    if cid == PLAYER_ID:
        return game.player.name
    c = characters(game).get(cid)
    return c.name if c else cid


def cast_list(game: GameState) -> str:
    """Static cast list (who is present lives in the scene block, so this never changes during a game)."""
    return (
        "\n".join(f"- id={c.id} | {c.name} ({c.role})" for c in game.base.characters)
        + f"\n- id={PLAYER_ID} | {game.player.name} (the player)"
    )


def world_brief(game: GameState) -> str:
    a = game.base.analysis
    if not a:
        return ""
    s = a.setting
    rules = "\n".join(f"- {r}" for r in s.world_rules)
    return f"{s.name} — {s.genre}; {s.era}. Tone: {s.tone}\n{s.summary}\nWorld rules:\n{rules}"


def shared_context(game: GameState) -> str:
    """Identical for every planner role and every call of a game: keep it free of anything that changes."""
    a = game.base.analysis
    style = "\n".join(f"- {s}" for s in (a.style_directives if a else [])) or "(none)"
    return (
        f"# SHARED CONTEXT — an interactive story\n\n## World\n{world_brief(game)}\n\n## Cast\n{cast_list(game)}\n\n"
        f"## The player\n{player_profile_text(game.player)}\n(Respect the player's tone preferences and content "
        f"boundaries in everything you do.)\n\n## Style directives from the card\n{style}"
    )


def system(game: GameState, role: str) -> str:
    return f"{shared_context(game)}\n\n# YOUR ROLE\n\n{role}"


def carried(game: GameState, viewer: str | None = None) -> str:
    """What the player is known to carry. An NPC viewer sees only what is not concealed; everyone else sees it all,
    marked. Assumed items (implied by the card, never stated by the player) are not established: see ``assumed``."""
    items = [i for i in game.inventory if not i.assumed]
    if viewer and viewer != PLAYER_ID:
        return "; ".join(i.name for i in items if not i.concealed) or "(nothing noted)"
    return (
        "; ".join(f"{i.name} (hidden)" if i.concealed else i.name for i in items)
        or "(nothing noted)"
    )


def assumed(game: GameState) -> str:
    """Items the engine assumed the player has (planner roles only): the player may confirm or deny them."""
    return "; ".join(i.name for i in game.inventory if i.assumed)


def public_scene(game: GameState, viewer: str | None = None) -> str:
    """The scene. ``viewer``: an NPC id (sees only the visible part of the inventory) or 'player' (the writer).
    Only planner roles (no viewer) see the assumed items; nobody may treat them as established."""
    sc = game.scene
    present = ", ".join(f"{name_of(game, i)} ({i})" for i in sc.present_character_ids) or "(nobody)"
    objects = "; ".join(sc.notable_objects) or "(none noted)"
    if viewer == PLAYER_ID:
        holder = "You carry"
    elif viewer:
        holder = f"{game.player.name} visibly carries"
    else:
        holder = f"{game.player.name} carries"
    maybe = assumed(game) if viewer is None else ""
    unconfirmed = (
        f"\n{game.player.name} may also carry (unconfirmed — only {game.player.name} can confirm or deny): {maybe}"
        if maybe
        else ""
    )
    return (
        f"Location: {sc.location}\nTime: {sc.time}\nAtmosphere: {sc.atmosphere}\nPresent: {present}\n"
        f"Notable things here: {objects}\n{holder}: {carried(game, viewer)}{unconfirmed}"
    )


def _entry_line(game: GameState, e: Entry, text: str = "") -> str:
    who = {"player": game.player.name, "narration": "Narrator", "prose": "Narrator"}.get(
        e.kind
    ) or name_of(game, e.speaker_id)
    return f"[turn {e.turn}] {who}: {text or e.text}"


def _seen_by(e: Entry, viewer: str | None) -> str:
    """The entry's text as ``viewer`` perceived it (player entries record what each NPC perceived since 0.3.1)."""
    if viewer and e.kind == "player" and e.perceived:
        return e.perceived.get(viewer, "")
    return e.text


def transcript(
    game: GameState, viewer: str | None = None, verbatim: int = TRANSCRIPT_VERBATIM
) -> str:
    """The current scene: older turns as summaries, the last ``verbatim`` turns in full.

    With a ``viewer`` only entries that character perceived are shown, and summaries are left out (they may
    mention things the viewer did not witness; the viewer's known events cover the older part instead).
    """
    entries = [
        e
        for e in game.transcript
        if e.kind in STORY_KINDS and e.scene == game.scene_index and e.text
    ]
    if viewer:
        entries = [e for e in entries if viewer in e.audience and _seen_by(e, viewer)]
    cutoff = game.turn - verbatim
    lines, summarized = [], set()
    for e in entries:
        if e.turn > cutoff:
            lines.append(_entry_line(game, e, _seen_by(e, viewer)))
        elif viewer is None and e.turn in game.turn_summaries:
            if e.turn not in summarized:
                summarized.add(e.turn)
                lines.append(f"[turn {e.turn}, summary] {game.turn_summaries[e.turn]}")
        elif viewer is None and e.turn > game.turn - LEGACY_TRANSCRIPT_TURNS:
            lines.append(_entry_line(game, e))
    return "\n".join(lines) or "(nothing yet in this scene)"


def scene_history(game: GameState) -> str:
    chapters = [f"Chapter {c.number} ({c.title or 'untitled'}): {c.summary}" for c in game.chapters]
    first = game.chapter_first_scene
    scenes = [f"Scene {i + 1}: {s}" for i, s in enumerate(game.scene_summaries) if i >= first]
    return "\n".join(chapters + scenes) or "(this is the first scene)"


def memory_denial(e: EventRecord) -> bool:
    """An event in which a character (not the player) says it does not remember, or was never told, something."""
    return e.source != "player" and bool(MEMORY_DENIAL.search(e.description))


def _known(game: GameState, cid: str) -> tuple[list[EventRecord], set[str], list[EventRecord]]:
    """(the events ``cid`` knows in ledger order, the ids always listed: seed events and reveals, the rest).

    Memory denials from earlier scenes are left out: within its scene a denial is part of the conversation; carried
    on, it makes the character keep denying what it was told.
    """
    known = set(game.knowledge.get(cid, []))
    events = [
        e
        for e in game.ledger
        if e.id in known and (e.scene == game.scene_index or not memory_denial(e))
    ]
    always = {e.id for e in events if e.source in ("seed", "reveal")}
    return events, always, [e for e in events if e.id not in always]


def _recent_window(rest: list[EventRecord], recent: int, chunk: int) -> int:
    """How many of ``rest`` (oldest first) fall out of a recent window of ``recent`` events dropped ``chunk`` at a
    time: the list only grows at its end between drops, so a server's prefix cache keeps matching."""
    over = len(rest) - recent
    return -(-over // chunk) * chunk if over > 0 else 0


def _capped(rest: list[EventRecord], cid: str, s: GameSettings) -> list[EventRecord]:
    """The non-seed events the [game] cap lists: the recent window plus the own-events tail."""
    dropped = _recent_window(rest, s.actor_recent_events, s.actor_event_chunk)
    own = [e for e in rest[:dropped] if cid in e.actor_ids]
    tail = own[-s.actor_own_events :] if s.actor_own_events else []
    return tail + rest[dropped:]


def recall_candidates(
    game: GameState,
    cid: str,
    settings: GameSettings | None = None,
    nlp: NlpSettings | None = None,
) -> tuple[list[EventRecord], int]:
    """[nlp] memory: the older events ``cid`` knows that its recent window leaves out, and how many of them to recall.

    The budget is the [game] cap's: the recalled events fill what the cap would have listed beyond the (shorter)
    recent window, so the prompt stays the same size and only the selection changes.
    """
    s, n = settings or game_settings(), nlp or nlp_settings()
    _, _, rest = _known(game, cid)
    dropped = _recent_window(rest, n.memory_recent, n.memory_chunk)
    budget = len(_capped(rest, cid, s))
    return rest[:dropped], max(0, budget - (len(rest) - dropped))


def memory_query(game: GameState, cid: str, action: PlayerAction) -> str:
    """What ``cid`` recalls by: who and where it is, and what it just perceived of the player."""
    perceived = perceived_by(action, cid) or "(nothing)"
    return (
        f"{name_of(game, cid)} at {game.scene.location}. {game.player.name} says/does: {perceived}"
    )


def known_events(
    game: GameState,
    cid: str,
    settings: GameSettings | None = None,
    recalled: Sequence[EventRecord] | None = None,
) -> str:
    """The ledger events a character knows, capped so the actor prompt stays bounded in long games.

    Always kept: seed events (backstory knowledge) and reveals made to the character. Of the rest, the recent ones
    (between actor_recent_events - actor_event_chunk + 1 and actor_recent_events of them: older events are dropped a
    whole chunk at a time, so the list only grows at its end between drops and a server's prefix cache keeps
    matching), plus the actor_own_events most recent dropped ones the character acted in itself. Order is kept.
    Limits come from ``models.toml [game]``.

    ``recalled`` (``[nlp] memory``; None: off): the recent window is ``memory_recent`` events instead, and the
    ``recalled`` older events are listed separately by ``actor_user``.
    """
    s = settings or game_settings()
    events, always, rest = _known(game, cid)
    if recalled is None:
        keep = always | {e.id for e in _capped(rest, cid, s)}
    else:
        n = nlp_settings()
        dropped = _recent_window(rest, n.memory_recent, n.memory_chunk)
        keep = always | {e.id for e in rest[dropped:]}
    lines = [f"- [{e.id}] {e.description}" for e in events if e.id in keep]
    omitted = len(events) - len(
        lines
    )  # recalled ones included: the count must not change the cached prefix
    if omitted:
        lines.insert(
            0,
            f"(…{omitted} older events you witnessed are not listed; you remember them only vaguely)",
        )
    return "\n".join(lines) or "(nothing recorded)"


def who_knows(game: GameState) -> str:
    """The most recent private events and who knows them (for the omniscient roles, so they respect it)."""
    private = [e for e in game.ledger if not e.public and e.source != "seed"][-WHO_KNOWS_EVENTS:]
    return (
        "\n".join(
            f"- [{e.id}] {e.description} — known only by: "
            + ", ".join(name_of(game, c) for c in sorted({*e.witness_ids, *e.actor_ids}))
            for e in private
        )
        or "(nothing private yet)"
    )


def thread_list(game: GameState) -> list[dict]:
    return [
        {
            "id": t.id,
            "title": t.title,
            "stakes": t.stakes,
            "status": game.thread_status.get(t.id, "open"),
        }
        for t in game.threads
    ]


STALL_TURNS = 3  # turns in which nothing consequential happened
ARC_DRIFT_TURNS = 6  # turns the story has moved without touching the arc


def recent_beats(game: GameState, n: int = 4) -> str:
    kinds = game.beat_history[-n:]
    pressures = game.pressure_history[-len(kinds) :] if game.pressure_history else []
    pressures = [""] * (len(kinds) - len(pressures)) + pressures
    return (
        ", ".join(f"{k}/{p}" if p else k for k, p in zip(kinds, pressures, strict=False))
        or "(none)"
    )


def pacing(game: GameState) -> str:
    stalled = game.turn - game.last_advance_turn
    drift = game.turn - game.last_arc_turn
    lines = [
        f"Turns in this scene: {game.scene_turns} (soft limit {SCENE_SOFT_TURNS})",
        f"Turns since anything consequential happened: {stalled}",
        f"Turns since the planned arc (milestones/threads) last moved: {drift}",
        f"Recent beats, kind/pressure (oldest first): {recent_beats(game)}",
        f"Previous beat status: {game.beat_status}",
    ]
    chapter = game.pressure_history[game.chapter_first_beat :]
    if chapter:
        lines.append(
            "Pressure of the beats this chapter: "
            + ", ".join(f"{chapter.count(k)} {k}" for k in ("low", "medium", "high"))
        )
    flat = next((i for i, p in enumerate(reversed(chapter)) if p != "medium"), len(chapter))
    if game.pressure_history[-1:] == ["high"]:
        lines.append("THE LAST BEAT WAS HIGH PRESSURE: let this one breathe (low or medium).")
    elif flat >= FLAT_PRESSURE_BEATS:
        lines.append(
            f"THE PRESSURE HAS BEEN FLAT ({flat} medium beats in a row): vary it — a quiet low beat (texture, "
            "character, room to breathe), or a high one if the story has earned it."
        )
    if game.scene_turns >= SCENE_SOFT_TURNS:
        lines.append(
            "THE SCENE HAS RUN LONG: look for a natural exit (a cut, a departure, an interruption, a time skip)."
        )
    if stalled >= STALL_TURNS:
        lines.append(
            "THE STORY IS IDLING: something should change — news, an arrival, a shift in someone's mood or plan. "
            "It need not be a confrontation or a dilemma."
        )
    elif drift >= ARC_DRIFT_TURNS:
        lines.append(
            "THE PLAYER IS FOLLOWING THEIR OWN PATH: build on it. Adapt the arc to it (new threads or a "
            "revision) rather than pulling them back."
        )
    return "\n".join(lines)


def ooc_wishes(game: GameState) -> str:
    if not game.ooc_notes:
        return ""
    return (
        "\n\nPLAYER'S OUT-OF-CHARACTER WISHES (honour them unless they would break the story's consistency):\n"
        + "\n".join(f"- {n}" for n in game.ooc_notes)
    )


def _chapter_arc(game: GameState) -> str:
    """Chapter-static arc frame (changes only on arc revisions and new chapters)."""
    arc = game.arc
    title = f"CHAPTER {game.chapter}{': ' + game.chapter_title if game.chapter_title else ''}"
    return f"{title}\nPREMISE: {arc.premise}\nCENTRAL QUESTION: {arc.central_question}"


# --- interpreter -------------------------------------------------------------------

INTERPRETER_SYSTEM = """You are the Interpreter of an interactive-fiction engine. You turn the player's raw input into a \
structured action. You never add anything the player did not state, and you never decide outcomes.

- Player input may mix dialogue (quoted or plain), actions (often in *asterisks* or first person) and out-of-character \
remarks (in (( )) or [ ]).
- Judge each attempted world change against the scene and world rules: 'impossible' only if it contradicts \
established facts (an absent object, an absent person, broken physics); 'questionable' if it is risky or uncertain.
- The player has authority over facts about their own character — what they carry, their body, who they are, their \
past, what they know. What the player has established: their profile, what they stated or did earlier, and what this \
input establishes outside their spoken words (actions, hidden actions, thoughts, OOC notes). Their narration is the \
truth ("he turns out his pockets, which are empty"). A claim in their spoken words is true too — about something not \
established yet, it establishes it — unless it contradicts what they have established: then it is a bluff. List \
each bluff in bluffs with the truth, and judge only the attempt to deceive, never the fact. Only the player \
establishes these facts: what the narrator or another character said or assumed about them (a demand for "your \
phone", a bulge an NPC claims to see) establishes nothing, and what the player "may also carry (unconfirmed)" is \
not established either — a claim that contradicts only those is true, not a bluff.
- observable_by_npcs is what EVERY present character perceives: exclude anything hidden (secret actions, thoughts) \
and the content of whispers.
- Whispered words, a note passed to one person, something shown only to one person: put the words or content \
verbatim in private_speech and the recipients in private_to_ids; observable_by_npcs may say that the player \
whispers to them, but not what.
- Hiding something on oneself (in a boot, under a coat) is a hidden action: leave it out of observable_by_npcs.
- Classify any out-of-character remark in ooc_request: "((Finish this chapter.))" or "((let's end the arc here))" -> \
end_chapter; "((wrap up this scene))" -> end_scene; "((skip to the next morning))" -> skip_time; any other wish about \
the story ("((make her less clingy))", "((more action please))") -> steer. Copy the remark into ooc_note.
- Use character ids exactly as listed."""


def interpreter_user(game: GameState, text: str) -> str:
    return (
        f"SCENE:\n{public_scene(game)}\n\nRECENT TRANSCRIPT:\n{transcript(game)}\n\n"
        f"PLAYER INPUT (turn {game.turn}):\n{text}"
    )


# --- director --------------------------------------------------------------------------

DIRECTOR_SYSTEM = f"""You are the Director of an interactive-fiction engine. You never write prose and never decide \
what the player does. You steer the story between player turns by choosing the next beat.

- Propose 2-4 candidate beats and score each 0-3 on: payoff (advances an established thread), plausibility, \
npc_motive (driven by an NPC's own goals), reversibility, player_fit (builds on what the player is doing and cares \
about). Choose one.
- THE PLAYER LEADS. When the player pursues something of their own — a side interest, a relationship, small talk, \
leaving, resting — follow it and give it consequences. Bring the arc back in only through NPC motives and natural \
openings, never by forcing it. Milestones are possibilities, not a schedule.
- PRESSURE FOLLOWS A CURVE. Give each beat a pressure. Most beats are low or medium: texture, character, a shift \
the player may pick up or ignore. A dilemma, ultimatum or threat that forces an immediate choice is high pressure — \
normally at most one per scene, never two in a row, and after one, let the story breathe. Not every beat needs the \
player to resolve something.
- Keep the story alive without pushing: read the PACING block. When nothing consequential has happened for a while, \
let something change (news, an arrival, an NPC acting on their own goals) — it need not be a confrontation. When the \
scene has run long, choose a beat that brings it to a natural end or cuts away.
- Vary the rhythm: never two surprises in a row; let an advance or complication land between them.
- A surprise must alter an existing thread or NPC plan, follow from established facts, carry a cost, leave an \
observable consequence and open new possibilities. Prefer the planned surprises when their setup exists.
- Respect milestone preconditions; do not force them to happen.
- Give private directions to NPCs as wants/attempts, never as scripted lines.
- An NPC knows only what they witnessed or were told: WHO KNOWS WHAT lists the private events and who knows them, \
and the player's private_speech is known only to private_to_ids. Never direct an NPC to use, mention or hint at \
something they do not know.
- Never script recall: do not direct an NPC to recite what the player told them, name what they were given or \
repeat a promise. Never script forgetting either: do not direct an NPC to deny, doubt or withhold what the player \
told them, or hedge on whether they were told. Direct them to respond; they recall what they actually know.
- Never invent facts about the player's past, possessions, relationships or earlier words; only the player \
establishes those. When the player states such a fact about themselves, it is true: never choose a beat that proves \
them wrong or has the world produce evidence against it (an NPC may still doubt them). Unconfirmed items are not \
established. A claim listed in the action's bluffs is a lie: NPCs may see through it or not, and the truth may come \
out.
- exit_character_ids: only characters who actually leave during this beat (the Game Master decides whether they do).
- The story is told from the player's point of view. NPCs may act out of the player's sight, but the player learns \
of it only through what they can perceive later (consequences, traces, news).
- When the player has started something of their own worth following, add it as a new thread (new_threads, new ids).
- Revise the arc (arc_revision_reason + new_milestones) when the player has defeated, ignored, transformed or \
walked away from its premise: build the new milestones on what the player is actually doing. Never railroad toward \
a fixed ending.
- Use ids exactly as listed; '{PLAYER_ID}' is the player."""

AFTER_OOC_NOTE = """The player just asked (out of character) to {what}. The new scene picks up after it: do not put \
pressure on a sleeping, resting or absent player; open the scene gently and let them act first."""

FINALE_NOTE = """ALL MILESTONES OF THIS ARC ARE DONE. Stage the finale of this chapter: pick the possible ending that best \
fits what has actually happened (set finale_ending to its title, or a short title of your own if none fits), and \
choose a beat that brings the central question to a head within the next few turns. The player's choices still \
decide how it resolves."""


def director_user(game: GameState, action: PlayerAction, reason: str) -> str:
    arc = game.arc
    milestones = [
        {
            "id": m.id,
            "title": m.title,
            "summary": m.summary,
            "preconditions": m.preconditions,
            "completion_condition": m.completion_condition,
            "status": game.milestone_status.get(m.id, "pending"),
        }
        for m in arc.milestones
    ]
    surprises = [
        s.model_dump(
            include={"id", "title", "description", "cause_foreshadowing", "affected_thread_id"}
        )
        for s in arc.surprises
    ]
    endings = [e.model_dump() for e in arc.possible_endings]
    profiles = [
        c.model_dump(include={"id", "name", "goals", "secrets", "fears"})
        for c in game.base.characters
    ]
    npc_now = {
        c.id: {
            "mood": game.npc_state[c.id].mood,
            "current_intent": game.npc_state[c.id].current_intent,
        }
        for c in game.base.characters
        if c.id in game.npc_state
    }
    beat = (
        f"[{game.current_beat.kind}/{game.current_beat.pressure}] {game.current_beat.description}"
        if game.current_beat
        else "(none yet)"
    )
    finale = f"\n\n{FINALE_NOTE}" if game.arc_state == "finale" else ""
    if game.finale_ending:
        finale += f"\nThe finale is steering toward: {game.finale_ending}"
    if game.pending_ooc:
        finale += "\n\n" + AFTER_OOC_NOTE.format(what=game.pending_ooc)
    finale = ooc_wishes(game) + finale  # a wish made this turn is already the last one in the list
    return (
        # chapter-static
        f"{_chapter_arc(game)}\n\nPOSSIBLE ENDINGS:\n{_json(endings)}\n\nPLANNED SURPRISES:\n{_json(surprises)}\n\n"
        f"REPLAN TRIGGERS:\n"
        + "\n".join(f"- {r}" for r in arc.replan_triggers)
        + f"\n\nNPC PROFILES (private):\n{_json(profiles)}\n\n"
        # slowly changing
        f"MILESTONES:\n{_json(milestones)}\n\nTHREADS:\n{_json(thread_list(game))}\n\nEARLIER:\n{scene_history(game)}\n\n"
        f"WHO KNOWS WHAT (recent private events):\n{who_knows(game)}\n\n"
        # volatile
        f"NPC STATE NOW (private):\n{_json(npc_now)}\n\nCURRENT SCENE GOAL: {game.scene.scene_goal}\nCURRENT BEAT: {beat}\n\n"
        f"SCENE:\n{public_scene(game)}\n\nPACING:\n{pacing(game)}\n\nTHIS SCENE SO FAR:\n{transcript(game)}\n\n"
        f"PLAYER'S ACTION THIS TURN:\n{action.model_dump_json(indent=1)}\n\nWHY YOU ARE CALLED: {reason}{finale}"
    )


# --- actor ------------------------------------------------------------------------------

ACTOR_SYSTEM = """You are {name}, a character in this interactive story. Another system handles narration, the world \
and the player; you only decide what {name} does and wants to say in this beat. A writer will turn your choice into \
prose in your voice, so give the gist of your speech (speech_intent), not polished lines.

- You know ONLY what is in your record, your known events and what you perceived. Do not use knowledge you lack. \
Your instinct is a nudge about what you want, not knowledge: ignore any part of it you have no way of knowing.
- When someone asks about something you cannot find in your known events or what you perceived, you do not \
remember it clearly: say so, deflect or ask — never invent names, details or terms.
- Keep it to one short beat: one thing you say and/or one action. Silence or a small gesture is fine when that is \
what {name} would do.
- You have your own life: when there is an opening, push your own immediate goal forward. But not every beat \
needs you to press {player} — read THE MOMENT; sometimes just be present, react, or go about your business.
- You may attempt things, but you never decide outcomes, and never decide what the player says, does or feels.
- What {player} has on them is what WHERE YOU ARE says you can see. You may suspect them of hiding something and \
press them, but never claim to see, feel or find something on {player} that is not listed there.
- Keep your secrets unless you deliberately choose to reveal one; if you do, list it in reveals with the recipients \
(who can hear you).
- Respect your portrayal boundaries and the player's content boundaries.

YOUR PRIVATE RECORD:
{record}"""


def actor_system(game: GameState, cid: str) -> str:
    c = characters(game)[cid]
    record = c.model_dump(exclude={"source_card_id", "id"})
    return system(
        game, ACTOR_SYSTEM.format(name=c.name, player=game.player.name, record=_json(record))
    )


def perceived_by(action: PlayerAction, cid: str) -> str:
    """What NPC ``cid`` perceives of the player's turn (empty: nothing). Never the raw input: it may hold whispers,
    hidden actions, thoughts and OOC remarks."""
    seen = action.observable_by_npcs.strip()
    private = action.private_speech.strip()
    if private and cid in action.private_to_ids:
        return f"{seen} (privately, to you) {private}".strip()
    if not seen and not private:
        return (
            action.summary
        )  # the interpreter left it empty; the summary may hold a whisper, so only without one
    return seen


MOMENT = {
    "low": "low pressure — a quiet moment; no need to press anyone, just be yourself in it",
    "medium": "medium pressure — something is shifting; react to it in your own way",
    "high": "high pressure — this is a moment that matters; act on what you want",
}


def actor_user(
    game: GameState,
    cid: str,
    action: PlayerAction,
    recalled: Sequence[EventRecord] | None = None,
) -> str:
    rt = game.npc_state.get(cid)
    direction = game.actor_directions.get(cid, "")
    perceived = perceived_by(action, cid) or "(nothing you could make out)"
    state = (
        f"Mood: {rt.mood}\nCurrent intent: {rt.current_intent}\nStance toward {game.player.name}: {rt.stance_toward_player}"
        if rt
        else ""
    )
    pressure = game.current_beat.pressure if game.current_beat else "medium"
    if action.ooc_request == "end_chapter":
        pressure = "low"
    return (
        f"EVENTS YOU KNOW ABOUT:\n{known_events(game, cid, recalled=recalled)}\n\n"  # append-only: grows at the end
        f"WHERE YOU ARE:\n{public_scene(game, viewer=cid)}\n\nWHAT YOU HAVE WITNESSED RECENTLY:\n{transcript(game, viewer=cid)}\n\n"
        f"YOUR CURRENT STATE:\n{state}\n\n"
        + (  # after the stable prefix: this list changes every beat
            "OLDER EVENTS YOU NOW RECALL (brought to mind by what is happening):\n"
            + "\n".join(f"- [{e.id}] {e.description}" for e in recalled)
            + "\n\n"
            if recalled
            else ""
        )
        + f"JUST NOW, {game.player.name} (the player): {perceived}\n\n"
        + (f"YOUR INSTINCT RIGHT NOW (private): {direction}\n\n" if direction else "")
        + f"THE MOMENT: {MOMENT.get(pressure, MOMENT['medium'])}\n\n"
        + "What do you do in this beat?"
    )


# --- adjudicator ---------------------------------------------------------------------------

ADJUDICATOR_SYSTEM = f"""You are the Game Master of an interactive-fiction engine. You decide what actually happens in \
this beat and hand a beat sheet to a separate writer, who turns it into prose. You do not write prose yourself.

ADJUDICATION
- The player's stated attempts happen as attempts; you decide uncertain outcomes consistently with the world rules. \
Impossible attempts do not succeed — record them in rejected with a reason.
- The player has authority over facts about their own character: what they carry, their body, who they are, their \
past, what they know. When they state such a fact or show it (turning out empty pockets), it is true — accept it — \
unless the player's action lists it in bluffs. What they "may also carry (unconfirmed)" was only assumed: never use \
it against them. An NPC may doubt or disbelieve a true claim, but the world never proves it wrong: no item turns up, \
no evidence appears. A denied unconfirmed item goes to player_loses; one the player uses or mentions having goes to \
player_gains.
- A bluff is a lie the player tells — but only if its truth rests on the player's own profile, words or actions. If \
it rests only on the narration, an NPC's words or an unconfirmed item, it is no bluff: the claim is true. Record what \
a real bluffer claimed as something they said ("the player claims to be a \
police officer"), never as a fact: the truth listed with the bluff stands, and an item they hide this turn goes to \
player_gains as concealed. NPCs believe the bluff or not by what they know and perceive; decide uncertain outcomes \
as usual — the truth may come out (a search finds the hidden phone).
- Accept, modify or reject each NPC proposal; reject a proposal that contradicts established state. NPC proposals \
conflict? Resolve once, fairly.
- An NPC can only use what they know: modify or reject a proposal or moment in which an NPC uses a private event \
they did not witness (WHO KNOWS WHAT) or the player's private_speech without being in private_to_ids.
- accepted_events: what actually happened, with witness_ids = everyone present who could perceive it (include \
'{PLAYER_ID}' when the player did). Whispered/hidden things have narrow witness lists and public=false.
- Record what the player establishes: a fact they state that is not a bluff (about themselves, their past, a person, a place), \
something they give, a promise or deal they make. Each is an accepted event with actor_ids ['{PLAYER_ID}'] that \
keeps their names, titles and key terms verbatim (e.g. "the player says her mentor is Ottoline Vask of \
Harrowmere"). Only the player establishes facts about the player's past: never commit ones they did not state.
- An NPC recalling what the player established earlier is remembering, not inventing: NPC MEMORY lists the earlier \
ledger events each proposing NPC witnessed or was told that bear on its proposal. Accept recall that matches them \
(a paraphrase is fine); modify or reject only recall that they contradict or that the NPC could not know. When an \
NPC says it does not remember, record that as what it said, never as a fact about what the player did or did not say.
- scene_update only for real changes. Close the scene (scene_closed + scene_summary) on a location/time jump, when \
the scene goal is resolved, or — once the scene has run long — at the first natural pause.
- Notable things = objects in this place right now, with their state (not people: who is here is tracked separately). \
When that changes (or the location changes), give the complete new list in scene_update.objects. What the player takes, is given or buys goes to player_gains; \
what they give away, drop or use up goes to player_loses. A thing held for a moment is neither. When a carried item \
changes (its state, or whether it is concealed on the player), put its old name in player_loses and the new version \
in player_gains. Mark items hidden on the player as concealed.
- A character the director plans to exit (PLANNED EXITS) leaves only if the beat has them leave: then list them in \
scene_update.remove_present_ids.
- story_moved: did anything consequential change this turn (a relationship, a plan, information, a location, a \
possession), on the planned arc or not? A quiet turn that deepens a relationship counts. It is false when the turn \
only restates positions, repeats demands, terms or threats already made, or re-describes the same standoff — \
however much is said.
- thread/milestone/npc updates only when something actually changed. Mark a milestone reached only when its \
completion condition is clearly and observably met, not when it merely comes into view.
- beat_status: has the director's current beat played out (landed), been made impossible/irrelevant (blocked), or is \
it still unfolding (in_progress)? A beat usually spans two to four turns. It has landed only when the situation it \
set up has played out and something new can start — not merely because the NPCs did what was directed this turn. \
While the player is still engaging with it, it is in_progress.

BEAT SHEET (for the writer)
- The beat sheet is the player's point of view: only what they can see, hear or otherwise perceive from where they \
are. Anything happening out of their sight or earshot (an NPC in another room, a whisper they cannot hear) goes into \
accepted_events with its own witnesses, never into the beat sheet.
- outcome: what the player perceives as the result of their attempts. Facts only: never the player's feelings, \
decisions, words or any action they did not state.
- The prose is in the second person: refer to the player as "you" in outcome, moments and may_state.
- moments: the accepted NPC actions and speech in order, plus notable world events. For speech give the gist in \
'says' (the writer voices it in character); keep each NPC's key_phrase verbatim if they had one. Never give lines \
to an NPC who made no proposal. Never include NPC secrets or inner thoughts unless revealed aloud this beat. \
Someone outside the cast (a clerk, a guard) gets 'who' = a short label ("the archivist"): never give their lines \
or actions to a cast member.
- may_state: facts the player now perceives or learns that the prose may state outright.
- closing_hook: one short concrete image the beat comes to rest on (under 20 words). Match the beat's pressure: for \
low or medium pressure, an open, unpressured moment (a lull, a gesture, a detail) the player may answer however they \
like — or not at all; only a high-pressure beat ends on something that demands a response. Not a recap, no option \
menus, no questions to the player.
- Do not repeat a moment from earlier turns (e.g. the same background figure doing the same thing) unless it changes.
- length: short for quick exchanges, medium normally, long only for big moments.
- Use ids exactly as listed."""


OOC_ADJUDICATOR = {
    "end_chapter": (
        "\nTHE PLAYER ASKED (out of character) TO END THE CHAPTER HERE. Let this beat settle into a resting "
        "point consistent with what they did: no new complications, nobody pursues or interrupts the "
        "player, low pressure. Set scene_closed with a scene_summary.\n"
    ),
    "end_scene": (
        "\nTHE PLAYER ASKED (out of character) TO WRAP UP THIS SCENE. Let this beat bring it to a natural end "
        "and set scene_closed with a scene_summary.\n"
    ),
    "skip_time": (
        "\nTHE PLAYER ASKED (out of character) TO SKIP AHEAD IN TIME. Let this beat close the scene "
        "(scene_closed + scene_summary) and set scene_update.time (and location, if it changes) to where the "
        "skip lands. Nothing dramatic happens to the player during the skip unless already established.\n"
    ),
}


def adjudicator_user(
    game: GameState,
    action: PlayerAction,
    proposals: dict[str, ActorProposal],
    exits: Sequence[str] = (),
) -> str:
    props = {
        cid: p.model_dump(
            include={
                "intent",
                "speech_intent",
                "key_phrase",
                "action",
                "proposed_events",
                "reveals",
            }
        )
        for cid, p in proposals.items()
    }
    milestones = [
        {
            "id": m.id,
            "title": m.title,
            "completion_condition": m.completion_condition,
            "status": game.milestone_status.get(m.id, "pending"),
        }
        for m in game.arc.milestones
        if game.milestone_status.get(m.id, "pending") in ("pending", "active")
    ]
    beat = (
        game.current_beat.model_dump(include={"description", "kind", "pressure", "thread_id"})
        if game.current_beat
        else None
    )
    finale = ""
    if game.arc_state == "finale":
        finale = (
            f"\nTHIS IS THE CHAPTER FINALE (steering toward: {game.finale_ending or 'an ending that fits'}). "
            "Close the scene once the central question is resolved one way or another.\n"
        )
    finale += OOC_ADJUDICATOR.get(action.ooc_request, "")
    if game.ooc_notes:
        finale += f"{ooc_wishes(game)}\n"
    if exits:
        finale += (
            f"PLANNED EXITS (director): {', '.join(f'{name_of(game, c)} ({c})' for c in exits)}\n"
        )
    threads = [{k: t[k] for k in ("id", "title", "status")} for t in thread_list(game)]
    memory = npc_memory(game, proposals)
    return (
        f"{_chapter_arc(game)}\n\nOPEN MILESTONES:\n{_json(milestones)}\n\nTHREADS:\n{_json(threads)}\n\n"
        f"EARLIER:\n{scene_history(game)}\n\nWHO KNOWS WHAT (recent private events):\n{who_knows(game)}\n\n"
        f"SCENE GOAL (private): {game.scene.scene_goal}\nDIRECTOR'S BEAT (private): {_json(beat)}\n{finale}\n"
        f"SCENE:\n{public_scene(game)}\n\nPACING:\n{pacing(game)}\n\nTHIS SCENE SO FAR:\n{transcript(game)}\n\n"
        f"PLAYER ({PLAYER_ID}) THIS TURN:\n{action.model_dump_json(indent=1, exclude={'materiality'})}\n\n"
        f"NPC PROPOSALS:\n{_json(props) if props else '(no NPC acts this beat)'}"
        + (
            f"\n\nNPC MEMORY (what the proposing NPCs know that bears on their proposals):\n{memory}"
            if memory
            else ""
        )
    )


def _words(text: str) -> set[str]:
    return {w.lower().removesuffix("'s") for w in _WORD.findall(text)}


def proposal_evidence(game: GameState, cid: str, proposal: ActorProposal) -> list[EventRecord]:
    """The earlier player-established events ``cid`` knows that its proposal draws on, best first.

    The adjudicator sees only summaries of earlier scenes; without these it rejected an NPC's correct recall of what
    the player told it as "never established" (0.3.1 + NLP long games). Lexical: the words the proposal shares with
    an event, weighted by their rarity among the NPC's known events, so names and coined terms count and "Mira says"
    does not.
    """
    events = [e for e in _known(game, cid)[0] if PLAYER_ID in e.actor_ids and e.source != "seed"]
    query = _words(
        " ".join(
            [
                proposal.intent,
                proposal.speech_intent,
                proposal.key_phrase,
                proposal.action,
                *proposal.proposed_events,
                *(r.fact for r in proposal.reveals),
            ]
        )
    )
    docs = [_words(e.description) for e in events]
    df: dict[str, int] = {}
    for d in docs:
        for w in d:
            df[w] = df.get(w, 0) + 1
    scored = []
    for e, d in zip(events, docs, strict=True):
        score = sum(math.log((len(docs) + 1) / df[w]) for w in d & query)
        if score >= EVIDENCE_MIN_SCORE:
            scored.append((score, e))
    scored.sort(key=lambda x: (-x[0], -x[1].turn))
    floor = scored[0][0] * EVIDENCE_RELATIVE if scored else 0.0
    return [e for score, e in scored[:EVIDENCE_EVENTS] if score >= floor]


def npc_memory(game: GameState, proposals: dict[str, ActorProposal]) -> str:
    """NPC MEMORY for the adjudicator: per proposing NPC, the earlier events its proposal draws on."""
    return "\n".join(
        f"- {name_of(game, cid)} knows [{e.id}] (turn {e.turn}): {e.description}"
        for cid, p in proposals.items()
        for e in proposal_evidence(game, cid, p)
    )


# --- continuity check (planner reviews the writer's prose) -------------------------------------

CONTINUITY_SYSTEM = f"""You are the continuity editor of an interactive-fiction engine. A writer model has turned the \
Game Master's beat sheet into prose. You check that the prose is faithful to what was decided. You never rewrite it.

Flag only real problems:
- invented_fact: the prose establishes something that changes the story — a new object, person, injury, location, \
event, or piece of information that is not in the beat sheet, the accepted events or the scene. Atmosphere, sensory \
detail, gestures, expressions and paraphrased dialogue are NOT problems.
- contradiction: conflicts with the scene, the accepted events or the earlier prose (who is present, where things \
are, what already happened, a person's pronouns or gender as the player profile, the events or the earlier prose \
give them).
- player_agency: the prose makes the player say, do, decide, think or feel anything beyond their own input, or \
contradicts what the player wrote about their own character (an item they said they lack turns up on them), \
unless the accepted events record it as a bluff. \
Describing the immediate result of what they wrote, or what they perceive, is fine.
- secret_leak: the prose states or clearly hints at a listed secret that the beat sheet does not allow it to state.
- missing_moment: the outcome, a key phrase, or a moment that matters for the story is missing or reversed.
- wrong_speaker: a line is attributed to the wrong character, or to a character who is not present — including the \
lines of someone outside the cast (a clerk, an archivist) given to a cast member.
- pov_leak: the prose narrates something the player cannot perceive from where they are (an NPC alone in another \
room, a whisper out of earshot) — the story is told from the player's point of view.

Verdict: 'rewrite' only if at least one issue would corrupt the story state, leak a secret, narrate what the \
player cannot perceive, or take the player's agency; 'minor' for small slips; 'ok' if faithful. Quote the prose exactly and give the writer a concrete fix. \
'{PLAYER_ID}' is the player."""


def continuity_system(game: GameState) -> str:
    return system(game, CONTINUITY_SYSTEM)


def continuity_user(
    game: GameState,
    prose: str,
    sheet: BeatSheet,
    player_text: str,
    facts: list[str],
    previous: str,
    suspects: Sequence[str] = (),
    missing: Sequence[str] = (),
) -> str:
    secrets = {
        c.name: c.secrets for c in game.base.characters if c.secrets
    }  # all of them: static, cache-friendly
    flagged = ""
    if suspects:
        flagged = (
            "\n\nA KEYWORD CHECK FLAGGED THESE FRAGMENTS AS POSSIBLY ACTING FOR THE PLAYER — judge each: flag "
            "player_agency only if the prose really makes the player say, do, decide or feel something they did "
            'not write ("she waits until you answer" does not):\n'
            + "\n".join(f"- …{s}…" for s in suspects)
        )
    if missing:
        flagged += (
            "\n\nA MODEL CHECK SUGGESTS THESE PLANNED MOMENTS MAY BE MISSING FROM THE PROSE — verify each against "
            "the prose: flag missing_moment only if it is really absent (a paraphrase or an implied action counts as "
            "present):\n" + "\n".join(f"- {m}" for m in missing)
        )
    return (
        f"CHARACTER SECRETS (must not leak unless the beat sheet's may_state allows it):\n{_json(secrets)}\n\n"
        f"SCENE (after this beat):\n{public_scene(game)}\n\nPREVIOUS PROSE:\n{previous or '(none)'}\n\n"
        f"PLAYER ({game.player.name}) WROTE:\n{player_text or '(nothing — this is a narration-only beat)'}\n\n"
        f"ACCEPTED EVENTS THIS BEAT:\n"
        + ("\n".join(f"- {f}" for f in facts) or "(none)")
        + f"\n\nBEAT SHEET:\n{sheet.model_dump_json(indent=1)}\n\nPROSE TO CHECK:\n{prose}{flagged}"
    )


# --- narration plans: opening, chapter opening, epilogue ---------------------------------------

NARRATION_PLAN_SYSTEM = f"""You are the Game Master of an interactive-fiction engine. You plan a narration beat for a \
separate writer, who turns your beat sheet into prose. You do not write prose yourself.

- {{purpose}}
- outcome: leave empty unless the player just did something.
- moments: what visibly happens, in order; for NPC speech give the gist in 'says'.
- Never decide the player's words, actions, decisions or feelings. Do not reveal NPC secrets.
- closing_hook: the situation the beat ends on{{hook_rule}}
- npc_updates: each present NPC's mood (and stance toward the player if it is clear).
- For an opening: scene_objects = the notable things in this place now (with their state), and player_carries = what \
the player has on them (concealed if hidden on them). Something the player carries is never a scene object. Only \
the player profile establishes what the player has: anything else they plausibly carry (because the card or the \
scene implies it) is assumed = true, and the beat sheet never shows it.
- Use ids exactly as listed; '{PLAYER_ID}' is the player."""

PURPOSES = {
    "opening": (
        (
            "Plan the opening beat of the story: establish the opening scene, adapted to the player integration, "
            "following the card's opening for situation and the primary character's entrance."
        ),
        ", inviting the player to act. No option menus, no questions to the player.",
    ),
    "chapter": (
        (
            "Plan the opening beat of a new chapter: bridge the time skip, establish the new scene and make the "
            "new tension felt."
        ),
        ", inviting the player to act. No option menus, no questions to the player.",
    ),
    "epilogue": (
        (
            "Plan the epilogue that closes the story: show the consequences of how it ended for the world and for "
            "each important character, in a few moments. Length long."
        ),
        " — a final image. The story is over.",
    ),
}


def narration_plan_system(game: GameState, purpose: str) -> str:
    text, hook = PURPOSES[purpose]
    return system(game, NARRATION_PLAN_SYSTEM.format(purpose=text, hook_rule=hook))


def opening_user(game: GameState) -> str:
    base = game.base
    integration = (
        base.player_integration.model_dump(include={"in_world_role", "reason_present", "hooks"})
        if base.player_integration
        else {}
    )
    situation = base.analysis.opening_situation if base.analysis else ""
    if (
        game.greeting
    ):  # an alternate opening: the analysis summarised the card's first message, not this one
        text = render_macros(game.card_first_mes, base.card_name, game.player.name).strip()
        if len(text) > GREETING_CHARS:
            text = text[:GREETING_CHARS].rsplit(" ", 1)[0] + " …"
        situation = (
            f"(the player chose the card's alternate opening {game.greeting}; follow it)\n{text}"
        )
    return (
        f"PLAYER INTEGRATION:\n{_json(integration)}\n\nOPENING SITUATION FROM THE CARD:\n{situation}\n\n"
        f"OPENING SCENE:\n{public_scene(game)}\nSCENE GOAL (private): {game.scene.scene_goal}"
    )


def chapter_opening_user(game: GameState, time_skip: str) -> str:
    return (
        f"STORY SO FAR:\n{scene_history(game)}\n\n{_chapter_arc(game)} (the central question is private)\n"
        f"TIME SKIP: {time_skip or 'none'}\n\nOPENING SCENE:\n{public_scene(game)}\nSCENE GOAL (private): {game.scene.scene_goal}"
    )


def epilogue_user(game: GameState) -> str:
    npcs = {
        c.name: game.npc_state[c.id].model_dump(include={"mood", "stance_toward_player"})
        for c in game.base.characters
        if c.id in game.npc_state
    }
    return (
        f"STORY SO FAR:\n{scene_history(game)}\n\nTHREADS:\n{_json(thread_list(game))}\n\n"
        f"HOW IT ENDED: {game.finale_ending or '(see the story so far)'}\n\nCHARACTERS NOW:\n{_json(npcs)}\n\n"
        f"LAST SCENE:\n{transcript(game)}"
    )


# --- arc planner (new chapter) -----------------------------------------------------------------

ARC_PLANNER_SYSTEM = f"""You are the Director of an interactive-fiction engine. A chapter of the story has just ended. \
Design the next chapter so the story can continue: it must grow out of what actually happened, not restart it.

- previous_summary: what the ended chapter amounted to.
- time_skip and scene: where and when the new chapter opens (present_character_ids may include '{PLAYER_ID}'), and \
its scene goal.
- First re-evaluate the ended chapter as a whole. It may have ended at the player's request before its milestones \
were reached: carry over the unfinished milestones and threads that still matter into the new arc, drop the rest, \
and build on what actually happened and what the player showed interest in — not on what was planned.
- new_threads: 1-3 threads seeded by the ending, the NPCs' changed goals, unresolved secrets or unused surprises. \
Use new ids (e.g. t{{n}}a). Existing open threads stay open on their own.
- arc: a fresh premise, central question, 4-6 milestones (with preconditions and observable completion conditions, \
none requiring a specific player decision), 2-4 causally grounded surprises, 2-4 divergent possible endings, \
replan triggers and pacing notes. Use new milestone ids (e.g. c{{n}}m1) and surprise ids (c{{n}}s1).
- Drive it from the NPCs' own goals, secrets and fears, and from the player's demonstrated interests.
- Use character ids exactly as listed."""


def chapter_user(game: GameState) -> str:
    used = set(game.used_surprise_ids)
    npcs = [
        c.model_dump(include={"id", "name", "goals", "secrets", "fears"})
        | game.npc_state[c.id].model_dump(
            include={"mood", "stance_toward_player", "current_intent"}
        )
        for c in game.base.characters
        if c.id in game.npc_state
    ]
    unfinished = [
        m.model_dump(include={"id", "title", "summary", "completion_condition"})
        | {"status": game.milestone_status.get(m.id, "pending")}
        for m in game.arc.milestones
        if game.milestone_status.get(m.id, "pending") in ("pending", "active")
    ]
    return (
        f"ENDED {_chapter_arc(game)}\nHOW IT ENDED: {game.finale_ending or '(see the story so far)'}\n\n"
        f"UNFINISHED MILESTONES OF THE ENDED CHAPTER:\n{_json(unfinished) if unfinished else '(none — all were reached)'}\n\n"
        f"ITS POSSIBLE ENDINGS (as planned):\n{_json([e.model_dump(include={'title', 'description'}) for e in game.arc.possible_endings])}\n\n"
        f"STORY SO FAR:\n{scene_history(game)}\n\nTHREADS:\n{_json(thread_list(game))}\n\n"
        f"UNUSED SURPRISES:\n{_json([s.model_dump(include={'id', 'title', 'description'}) for s in game.arc.surprises if s.id not in used])}\n\n"
        f"OPEN QUESTIONS:\n{_json(game.arc.open_questions)}\n\nCHARACTERS NOW (private):\n{_json(npcs)}\n\n"
        f"CURRENT SCENE:\n{public_scene(game)}\n\nThe new chapter is number {game.chapter + 1}; "
        f"use '{game.chapter + 1}' for {{n}} in new ids."
    )
