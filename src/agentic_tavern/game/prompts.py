"""Prompts for the planner roles: Interpreter, Director, Actor, Adjudicator, Continuity editor, narration plans, Arc Planner.

Every builder takes only what that role is allowed to see; what that is, ``knowledge.py`` decides. The prose the
player reads is written by a separate writer model (see ``writer.py``) from the Adjudicator's beat sheet.

Prompt layout is cache-friendly (design doc §12), so a local planner server can reuse its KV cache:

- Every system prompt starts with the same SHARED CONTEXT (world, cast, player): static for the whole game and
  public, so every role may see it. A single-slot server reuses it across consecutive calls of different roles.
- Then the role's instructions (static per role; per character for actors), then the JSON schema (added by ``llm.client``).
- User messages run from the most stable content (chapter arc, static NPC profiles, append-only histories) to the
  most volatile (scene, transcript, this turn's action), so a per-role cache matches as far as possible.
"""

import json
import re
from typing import TYPE_CHECKING

from agentic_tavern.cards import render_macros
from agentic_tavern.models import PLAYER_ID, CharacterRecord, DirectorArc
from agentic_tavern.prompts import MILESTONE_WEIGHT_RULE, player_profile_text
from agentic_tavern.settings import GameSettings, MemorySettings

from . import budget as B
from . import card_calendar as cal
from . import entities as E
from . import gauges as G
from . import handoff as H
from . import knowledge as K
from . import on_line as OL
from . import places as PL
from . import play_layer as PLY
from . import scene_clock as SC
from . import threads as TH
from . import time_labels as T
from .enums import (
    OPEN_MILESTONES,
    PROSE_KINDS,
    STORY_KINDS,
    ArcState,
    AskStatus,
    EntryKind,
    EventScope,
    EventSource,
    FinaleAnswer,
    MilestoneStatus,
    OOCRequest,
    Pressure,
    Purpose,
    ThreadStatus,
)
from .ids import cast, is_adhoc, profiled, waiting_ids
from .world import (
    arc_progress,
    behind_budget,
    budget_progress,
    chapter_turn,
    climax,
    climax_resolved,
    held,
    item_label,
    may_restage,
    open_acts,
    slows_down,
    stale_milestones,
)

if TYPE_CHECKING:
    from collections.abc import Collection, Sequence

    from pydantic import BaseModel

    from agentic_tavern.models import Milestone

    from .llm_schemas import (
        ActorProposal,
        BeatSheet,
        CarriedItem,
        FinaleRead,
        PlayerAction,
        StoryDirection,
    )
    from .state import (
        AskItem,
        CameOut,
        Entry,
        EventRecord,
        GameState,
        KeptChoice,
        MemoryRecord,
        PendingRecord,
    )
    from .world import Question

# turns of the current scene shown verbatim; older turns appear as one-line summaries
TRANSCRIPT_VERBATIM = 3
LEGACY_TRANSCRIPT_TURNS = 10  # older saves have no turn summaries
SCENE_SOFT_TURNS = 8  # after this many turns a scene should look for its exit
# TASK-020 (EXP-040.F1): what a milestone's weight means, beside every list of milestones the planners see
MILESTONE_WEIGHT_NOTE = (
    "MILESTONE WEIGHT: each milestone above is marked by its weight in this story. A 'main' milestone is the card's "
    "own matter and the chapter needs it. A 'minor' one may wait, lapse, or come up at low pressure when the scene "
    "is already near it; never press a minor milestone into a scene whose stakes are something else."
)
FLAT_PRESSURE_BEATS = 5  # this many medium beats in a row count as a flat curve
# ceilings on the sections that grow with the game (``budget``): the newest items within a number of tokens
HISTORY_CHAPTER_TOKENS = 1500  # earlier chapters' summaries; chapters beyond it are listed by title
HISTORY_TITLES = 20  # titles listed for those chapters (the newest)
HISTORY_SCENE_TOKENS = 1500  # this chapter's closed scenes
# TASK-080: the calls made every turn (director, adjudicator, writer) keep less of it, so the section stops growing by
# about turn 100: in practice the newest chapter's summary and this chapter's newest scene, each part keeping at least
# one item. At 1500 each it grew to 2.6k tokens by turn 300 of EXP-105's soak (EXP-105.F2); the calls made once a
# chapter or for one person (the arc planner, the chapter's opening and close, promote) keep the larger ceilings
TURN_HISTORY_CHAPTER_TOKENS = 400
OPEN_TERMS_KEPT_TOKENS = 300  # TASK-089: the newest chapter's open terms, a line of their own
# TASK-092: the chapter as the play-layer call reads it, in full from its newest turn back: with the items and the
# call's thinking within Gemma 4 31B's 32 768 (a 63-turn chapter in full is 30k on its own; the 100-turn games' 22.5k)
PLAY_LAYER_CHAPTER_TOKENS = 16000
TERMS_VERBATIM = (
    TRANSCRIPT_VERBATIM + 1
)  # TASK-089: the close's last turns in full (the turn has moved on)
TURN_HISTORY_SCENE_TOKENS = 400
# TASK-091: the direction above the chapters, as the model writes it, its extract on each director call, and the
# card's intent carried with it. TASK-096: 350 without the chapter lines (premise 40 words, question 25, three endings
# of 35, the job 40: about 210 words)
DIRECTION_TOKENS = 350
# TASK-096: the choices made, kept by the engine: at most this many written at a close (the weightiest first), and the
# kept list within its tokens (the last-listed of the oldest chapters go first; a chapter keeps its first two)
DIRECTION_CHOICES = 6
KEPT_CHOICES_TOKENS = 500
KEPT_CHOICES_A_CHAPTER = 2
# TASK-121.3: what came out or was done, kept by the engine: at most this many written at a close (the most important
# first), and the kept list within its tokens (the last-listed of the oldest chapters go first; a chapter keeps its
# first three). Measured: 240 to 1 607 tokens at chapters 2 to 6 of TASK-112's games
CAME_OUT_A_CLOSE = 10
CAME_OUT_TOKENS = 1500
CAME_OUT_A_CHAPTER = 3
DIRECTION_EXTRACT_TOKENS = 150
CARD_INTENT_TOKENS = 200
# TASK-097.1: the ended chapter's turn summaries in the direction's input, the oldest kept (the missed choices were
# early in the chapter)
DIRECTION_TURNS_TOKENS = 4000
CLOSED_THREADS = 8  # resolved or dropped threads listed (the latest in the list)
INTRODUCED_TOKENS = 600  # people introduced in play listed for planner roles (present ones always)
NPC_STATE_NEWCOMERS = 6  # voiced newcomers in the director's NPC STATE NOW (the latest; present ones always; TASK-065.3)
# TASK-065: the fixed sections that grow with the game keep their newest or relevant part
INTRODUCED_ITEMS = (
    10  # a voiced person's newest events in WHAT INTRODUCED PEOPLE KNOW (and every reveal to them)
)
INTRODUCED_PEOPLE = 3  # the voiced people it lists, the most recently active
PROFILES_EARLIER = (
    4  # promoted people in the director's profiles who acted before this scene, the most recent
)
PROFILES_EARLIER_TURNS = 20  # how long before the scene's start they may have acted
ASKS_RECENT_TURNS = (
    5  # the director sees a character's whole asks list when present or in an event of these turns
)
ASKS_AWAY_ITEMS = (
    10  # the open items it sees of the others, the first put most recently (TASK-065, decision 5)
)
GREETING_CHARS = 4000  # an alternate opening's text shown to the opening plan


# the [game] and [memory] defaults, for callers without settings (tests, tools)
DEFAULT_GAME = GameSettings()
DEFAULT_MEMORY = MemorySettings()


# an actor direction that says what to do if the player does not: the chance comes first (0.4.x finale play-through,
# fifth run: Leo ch. 2, "if she does not say it, he will", and he said it in the same reply)
_CONDITIONAL = re.compile(
    r"\b(?:if (?:s?he|they|you|\w+) (?:does|do|will|won't|doesn't|don't|refuses?|hesitates?|"
    r"stalls?|delays?)|unless|otherwise|or else)\b",
    re.IGNORECASE,
)
ACTOR_WAITS = (
    "If your instinct says what you will do if the player does not do something, this beat gives them the chance: "
    "you wait for their answer, and do it on a later beat only if they have not."
)


def _json(data: object) -> str:
    return json.dumps(data, ensure_ascii=False, indent=1)


def characters(game: GameState) -> dict[str, CharacterRecord]:
    """The cast by id: the card's characters and the people introduced in play."""
    return {c.id: c for c in cast(game)}


# TASK-116.3: how a person the player added and the story has not met yet is marked for the planners
NOT_YET_MET = "(added by the player: not in the story yet; nobody here has met them in it)"
# TASK-120.3: beside a waiting person the player asks after, for the adjudicator
ASKED_WHERE = "The player asks after them; where they are now (private: what anyone says of them rests on it): {where}"


def introduced_people(game: GameState, asked: Collection[str] = ()) -> str:
    """People the story introduced (not on the card), for the planner roles. Not in the shared context: it grows, so
    beyond ``INTRODUCED_TOKENS`` only those present and the most recently active are listed (in the order they came
    into the story). ``asked``: the waiting people the player's input names (TASK-120.3), each shown with where they
    are, so what is said of them rests on their record. TASK-120.4: a person added in this scene is left out until it
    ends (``handoff.quiet_ids``), unless asked after."""
    waiting = waiting_ids(game)
    quiet = H.quiet_ids(game, asked)
    people = [c for c in game.extras if c.id not in quiet]
    lines = [
        f"- id={c.id} | {c.name}"
        + (f" — {c.summary}" if c.summary else "")
        + (" (voiced by the adjudicator)" if is_adhoc(c) else " (an actor)")
        + (f" {NOT_YET_MET}" if c.id in waiting else "")
        + (
            f" {ASKED_WHERE.format(where=game.npc_state[c.id].whereabouts)}"
            if c.id in waiting and c.id in asked and game.npc_state[c.id].whereabouts
            else ""
        )
        for c in people
    ]
    if B.drop_oldest(lines, INTRODUCED_TOKENS) == 0:
        return "\n".join(lines)
    present = set(game.scene.present_character_ids)

    def recency(i: int) -> tuple[bool, int, int]:
        rt = game.npc_state.get(people[i].id)
        return people[i].id in present, rt.last_spoke_turn if rt else -1, i

    keep, total = set(), 0
    for i in sorted(range(len(lines)), key=recency, reverse=True):
        size = B.tokens(lines[i]) + 1
        if people[i].id in present or total + size <= INTRODUCED_TOKENS:
            keep.add(i)
            total += size
    left = len(lines) - len(keep)
    return "\n".join(
        [lines[i] for i in sorted(keep)]
        + [f"(…{left} others introduced earlier are not listed: refer to them by their full name)"]
    )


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
    # TASK-036: on a card with gauges, the card's sentences about its status line are the engine's to keep
    style = (
        "\n".join(f"- {s}" for s in G.directives(game, a.style_directives if a else [])) or "(none)"
    )
    # TASK-037.4: the card's layout, when it states one (stable for the whole game, so it stays in the prefix)
    layout = PL.layout_section(game)
    places = (
        f"## Places as the card lays them out (the ids are the places' ids)\n{layout}\n\n"
        if layout
        else ""
    )
    return (
        f"# SHARED CONTEXT — an interactive story\n\n## World\n{world_brief(game)}\n\n{places}## Cast\n{cast_list(game)}\n\n"
        f"## The player\n{player_profile_text(game.player)}\n(Respect the player's tone preferences and content "
        f"boundaries in everything you do.)\n\n## Style directives from the card\n{style}"
    )


def system(game: GameState, role: str) -> str:
    return f"{shared_context(game)}\n\n# YOUR ROLE\n\n{role}"


def _item(item: CarriedItem, *, with_id: bool) -> str:
    """'[i2] a phone (in hand) (hidden)': the id only for planner roles, which refer to items by it."""
    ref = f"[{item.id}] " if with_id and item.id else ""
    return ref + item_label(item) + (" (hidden)" if item.concealed else "")


def carried(game: GameState, viewer: str | None = None) -> str:
    """What the player is known to carry, as ``viewer`` may know it (``K.carried_items``), hidden items marked;
    planner roles (no viewer) also see each item's id."""
    return (
        "; ".join(_item(i, with_id=viewer is None) for i in K.carried_items(game, viewer))
        or "(nothing noted)"
    )


def places_list(game: GameState, text: str = "") -> str:
    """The places the adjudicator may name by id (TASK-035.6): the scene's, those ``text`` names, the most recent,
    to ``entities.LISTED_PLACES``; the ids for ``scene_update.place_id``. A place that is part of another says so
    (TASK-037.1)."""
    out = []
    for e in E.listed_places(game, text):
        up = E.get(game, e.parent_id) if e.parent_id else None
        out.append(
            f"- [{e.id}] {e.name}"
            + (f", in {up.name} [{up.id}]" if up is not None else "")
            + (" (here)" if e.id == game.scene.place_id else "")
        )
    return "\n".join(out)


def assumed(game: GameState) -> str:
    """Items the engine assumed the player has (planner roles only): the player may confirm or deny them."""
    return "; ".join(_item(i, with_id=True) for i in K.assumed_items(game))


def public_scene(game: GameState, viewer: str | None = None, asked: Collection[str] = ()) -> str:
    """The scene. ``viewer``: an NPC id (sees only the visible part of the inventory) or 'player' (the writer).
    Only planner roles (no viewer) see the assumed items; nobody may treat them as established. ``asked``: the waiting
    people the player's input names (``introduced_people``)."""
    sc = game.scene
    # TASK-122.2: a person on the line is listed apart, as a voice; their own actor is told they are not here
    present = ", ".join(f"{name_of(game, i)} ({i})" for i in OL.in_body(game)) or "(nobody)"
    present += OL.scene_lines(game, viewer, lambda i: f"{name_of(game, i)} ({i})")
    # TASK-037.6: the things of the scene's place; a planner sees each one's id, by which it keeps it
    if held := PL.things(game, sc.place_id):
        objects = "; ".join(PL.thing_line(t, with_id=viewer is None) for t in held)
    else:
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
    introduced = introduced_people(game, asked) if viewer is None else ""
    # planner roles see the place's id (TASK-035), its parent, ways and note (TASK-037.6); a viewer its name with its
    # parent's (the header) and the things here, never their ids
    where = (PL.planner_place(game) or sc.location) if viewer is None else sc.location
    people = ""
    if viewer is None:  # TASK-037.7: who was left where
        if left := PL.left_here(game):
            people += f"\nLast seen here, not in the scene now: {', '.join(left)}"
        if away := PL.elsewhere(game):
            people += f"\nElsewhere, where last seen: {'; '.join(away[-8:])}"
    # TASK-042: the time is the engine's; the planners also see its clock and the times set in the story
    time = SC.label(game, viewer) + (
        f"\n{clock}" if (clock := SC.planner_lines(game, viewer)) else ""
    )
    return (
        f"Location: {where}\nTime: {time}\nAtmosphere: {sc.atmosphere}\nPresent: {present}{people}\n"
        f"Notable things here: {objects}\n{holder}: {carried(game, viewer)}{unconfirmed}"
        + (
            f"\nPeople introduced in play (not on the card; use these ids for them):\n{introduced}"
            if introduced
            else ""
        )
    )


def _entry_line(game: GameState, e: Entry, text: str = "") -> str:
    who = {
        EntryKind.PLAYER: game.player.name,
        EntryKind.NARRATION: "Narrator",
        EntryKind.PROSE: "Narrator",
    }.get(e.kind) or name_of(game, e.speaker_id)
    return f"[turn {e.turn}] {who}: {G.strip(game, text or e.text)}"  # TASK-036: without the engine's line


def transcript(
    game: GameState, viewer: str | None = None, verbatim: int = TRANSCRIPT_VERBATIM
) -> str:
    """The current scene: older turns as summaries, the last ``verbatim`` turns in full.

    With a ``viewer`` only entries that character perceived are shown, and summaries are left out (they may
    mention things the viewer did not witness; the viewer's known events cover the older part instead).
    """
    return "\n".join(transcript_lines(game, viewer, verbatim)) or NO_TRANSCRIPT


NO_TRANSCRIPT = "(nothing yet in this scene)"


def transcript_lines(
    game: GameState, viewer: str | None = None, verbatim: int = TRANSCRIPT_VERBATIM
) -> list[str]:
    """``transcript``'s lines."""
    entries = [
        e
        for e in game.transcript
        if e.kind in STORY_KINDS and e.scene == game.scene_index and e.text
    ]
    entries = [e for e in entries if K.witnessed(e, viewer)]
    cutoff = game.turn - verbatim
    lines, summarized = [], set()
    for e in entries:
        if e.turn > cutoff:
            lines.append(_entry_line(game, e, K.seen_by(e, viewer)))
        elif viewer is None and e.turn in game.turn_summaries:
            if e.turn not in summarized:
                summarized.add(e.turn)
                lines.append(f"[turn {e.turn}, summary] {game.turn_summaries[e.turn]}")
        elif viewer is None and e.turn > game.turn - LEGACY_TRANSCRIPT_TURNS:
            lines.append(_entry_line(game, e))
    return lines


def history_items(
    game: GameState,
    chapter_tokens: int = HISTORY_CHAPTER_TOKENS,
    scene_tokens: int = HISTORY_SCENE_TOKENS,
) -> list[str]:
    """The story before this scene, one line each: the earlier chapters' summaries, then this chapter's closed
    scenes, each part within its ceiling (the newest kept; older chapters by title, older scenes counted)."""
    chapters = [f"Chapter {c.number} ({c.title or 'untitled'}): {c.summary}" for c in game.chapters]
    cut = B.drop_oldest(chapters, chapter_tokens, keep=1)
    titles = [f"{c.number} ({c.title or 'untitled'})" for c in game.chapters[:cut]]
    first = game.chapter_first_scene
    scenes = [f"Scene {i + 1}: {s}" for i, s in enumerate(game.scene_summaries) if i >= first]
    skip = B.drop_oldest(scenes, scene_tokens, keep=1)
    older = (
        "Earlier chapters, by title: "
        + ("…; " if len(titles) > HISTORY_TITLES else "")
        + "; ".join(titles[-HISTORY_TITLES:])
    )
    return (
        ([older] if titles else [])
        + chapters[cut:]
        + kept_terms_items(game)
        + ([f"(…{skip} earlier scenes of this chapter are not listed)"] if skip else [])
        + scenes[skip:]
    )


def kept_terms_items(game: GameState) -> list[str]:
    """TASK-089: the open terms kept at the last chapter's close, one line after the chapter summaries; none
    without them."""
    if not game.chapters or not game.chapters[-1].open_terms:
        return []
    last = game.chapters[-1]
    return [f"Still open as chapter {last.number} ended: " + "; ".join(last.open_terms)]


def turn_history_items(game: GameState) -> list[str]:
    """``history_items`` as the calls made every turn see it (TASK-080)."""
    return history_items(game, TURN_HISTORY_CHAPTER_TOKENS, TURN_HISTORY_SCENE_TOKENS)


def scene_history(game: GameState) -> str:
    """The story before this scene for the calls made once a chapter or for one person, at the larger ceilings."""
    return "\n".join(history_items(game)) or "(this is the first scene)"


def memory_query(game: GameState, cid: str, action: PlayerAction) -> str:
    """What ``cid`` recalls by: who and where it is, and what it just perceived of the player."""
    perceived = K.perceived_by(action, cid) or "(nothing)"
    return (
        f"{name_of(game, cid)} at {game.scene.location}. {game.player.name} says/does: {perceived}"
    )


def known_events(
    game: GameState,
    cid: str,
    settings: GameSettings = DEFAULT_GAME,
    recalled: Sequence[EventRecord] | None = None,
    *,
    mem: MemorySettings = DEFAULT_MEMORY,
) -> str:
    """The ledger events a character knows, capped so the actor prompt stays bounded in long games
    (``K.listed_events``; the limits come from ``tavern.toml [game]``)."""
    section = known_events_section(game, cid, settings, recalled, mem=mem)
    section.head = section.tail = ""
    return section.render()


# --- trimmable sections of the actor, director and adjudicator prompts (``budget.fit``) ---------------------------
# Over a role's budget, the lowest priority gives way first, oldest items first, down to its ``keep``.
ACTOR_KEEP_EVENTS = (
    20  # recent known events an actor keeps (its seed events and newest reveals always stay)
)
ACTOR_KEEP_RECALLED = 10  # [memory] recall: recalled older events kept
KEEP_TRANSCRIPT = 4  # lines of the scene so far
KEEP_HISTORY = 2  # lines of the story before this scene
KEEP_WHO_KNOWS = 5  # private events


def known_events_section(
    game: GameState,
    cid: str,
    settings: GameSettings = DEFAULT_GAME,
    recalled: Sequence[EventRecord] | None = None,
    *,
    mem: MemorySettings = DEFAULT_MEMORY,
) -> B.Section:
    """EVENTS YOU KNOW ABOUT (``known_events``): over budget the oldest events give way first, 10 at a time, but
    for the character's seed events and the newest reveals made to it (``K.known``)."""
    return memory_sections(game, cid, settings, recalled, mem=mem)[-1]


ACTOR_KEEP_MEMORIES = 10  # TASK-055: memories of earlier scenes an actor keeps over budget


MEMORIES_HEAD = "WHAT YOU REMEMBER OF EARLIER SCENES:\n"


def memory_line(game: GameState, m: MemoryRecord) -> str:
    return f"- (scene {m.scene + 1}) {m.text}" + (
        f" (as {name_of(game, m.claim_by)} told it)" if m.claim_by else ""
    )


# TASK-115.1: an event the character itself acted in, as its actor sees it. Its own statements were listed in full
# in the third person with nothing to say they were its own and already said, and the actor said them again (the
# actor first on 101 of 133 traced repeats, EXP-124.F4). ``ACTOR_NO_REPEAT`` names the mark.
OWN_MARK = "(yours, already said or done)"


def event_line(e: EventRecord, own: str = "") -> str:
    """One event of an actor's lists; ``own``: the character whose actor reads it. Its own events in the story carry
    OWN_MARK; its seed events (its backstory) do not: what happened before the story was not said in it."""
    mark = f"{OWN_MARK} " if own and own in e.actor_ids and e.source != EventSource.SEED else ""
    return f"- [{e.id}] {mark}{e.description}"


def _left_out(n: int) -> str:
    return f"(…{n} older events you witnessed are not listed; you remember them only vaguely)"


def _with_memories(
    game: GameState, cid: str, listed: list[EventRecord], omitted: int
) -> tuple[list[EventRecord], list[MemoryRecord]]:
    """``K.memories_shown`` with the sizes of the lines as this module renders them (TASK-082: a memory takes the
    place of raw events by size). The section's head and tail, and the left-out line the events section gains or
    lengthens, count against the memories, so the two sections are never longer than the events alone."""
    _, always, _ = K.known(game, cid)
    overhead = len(MEMORIES_HEAD) + len("\n\n") + len(_left_out(omitted + len(listed))) + 1
    if omitted:
        overhead -= len(_left_out(omitted)) + 1
    return K.memories_shown(
        game,
        cid,
        listed,
        always,
        lambda e: _line_size(e, cid),
        lambda m: len(memory_line(game, m)) + 1,
        overhead,
    )


def _line_size(e: EventRecord, own: str = "") -> int:
    return len(event_line(e, own)) + 1  # + the line break


def held_room(ceiling: int) -> int:
    """TASK-086: the most WHAT YOU HOLD of ``ceiling`` tokens and its rules in the actor's system prompt
    (``ACTOR_FACTS_RULES``) can take, in characters (``budget.tokens`` is 4 characters a token, and the block's
    ceiling counts each line's break)."""
    return 4 * ceiling + len("\n\n") + len(ACTOR_FACTS_RULES)


def recalled_beside(
    recalled: Sequence[EventRecord], room: int, own: str = ""
) -> tuple[list[EventRecord], list[str]]:
    """TASK-082, ``[facts] in_place_of_recalled``: (the recalled events left once ``room`` characters are taken from
    them by size, the oldest giving way first; the ids of those that gave way). TASK-086: the room is the block's
    most (``held_room``), taken before the block is chosen, so the block can show a fact whose event gave way."""
    gone = K.give_way(recalled, room, lambda e: _line_size(e, own))
    return [e for e in recalled if e.id not in gone], [e.id for e in recalled if e.id in gone]


def given_back(
    recalled: Sequence[EventRecord],
    gone: Sequence[str],
    held: B.Section,
    shown_events: set[str],
    own: str = "",
) -> tuple[list[EventRecord], list[str]]:
    """TASK-086: of the recalled events that gave way (``recalled_beside``), those the block did not need come back,
    the newest first, while the room they freed beyond the block and its rules still holds them; an event a fact in
    the block came from stays out (the block says it). Returns the recalled events in the prompt, in their order, and
    the ids still given way."""
    out = set(gone)
    spare = (
        sum(_line_size(e, own) for e in recalled if e.id in out)
        - len(held.render())
        - len(ACTOR_FACTS_RULES)
    )
    for e in reversed([e for e in recalled if e.id in out]):
        if e.id not in shown_events and _line_size(e, own) <= spare:
            out.discard(e.id)
            spare -= _line_size(e, own)
    return [e for e in recalled if e.id not in out], [i for i in gone if i in out]


def memory_sections(
    game: GameState,
    cid: str,
    settings: GameSettings = DEFAULT_GAME,
    recalled: Sequence[EventRecord] | None = None,
    *,
    mem: MemorySettings = DEFAULT_MEMORY,
    consolidation: bool = False,
) -> list[B.Section]:
    """The actor's memory: EVENTS YOU KNOW ABOUT, and with ``consolidation`` (``[memory]``, TASK-055) before it
    WHAT YOU REMEMBER OF EARLIER SCENES, which takes the place of raw events of the scenes the character has memories
    of, by size (TASK-082, ``K.memories_shown``). Without it, or without memories yet, the one section as before."""
    listed, omitted = K.listed_events(game, cid, settings, mem, recalled)
    _, always, _ = K.known(game, cid)
    out = []
    if consolidation:
        raw, shown = _with_memories(game, cid, listed, omitted)
        if shown:
            omitted += len(listed) - len(raw)
            listed = raw
            out.append(
                B.Section(
                    MEMORIES_HEAD,
                    [memory_line(game, m) for m in shown],
                    "\n\n",
                    priority=1,
                    keep=ACTOR_KEEP_MEMORIES,
                    chunk=5,
                )
            )
    out.append(_events_section(listed, always, omitted, cid))
    return out


def listed_raw(
    game: GameState,
    cid: str,
    settings: GameSettings = DEFAULT_GAME,
    recalled: Sequence[EventRecord] | None = None,
    *,
    mem: MemorySettings = DEFAULT_MEMORY,
    consolidation: bool = False,
) -> set[str]:
    """The ids of the events the actor's prompt lists raw before any budget cut: EVENTS YOU KNOW ABOUT as
    ``memory_sections`` builds it, and the recalled older events (TASK-067: WHAT YOU HOLD leaves their facts out)."""
    listed, omitted = K.listed_events(game, cid, settings, mem, recalled)
    if consolidation:
        listed, _ = _with_memories(game, cid, listed, omitted)
    return {e.id for e in listed} | {e.id for e in recalled or ()}


def _events_section(
    listed: Sequence[EventRecord], always: set[str], omitted: int, own: str = ""
) -> B.Section:
    return B.Section(
        "EVENTS YOU KNOW ABOUT:\n",
        [event_line(e, own) for e in listed],
        "\n\n",
        priority=1,
        keep=ACTOR_KEEP_EVENTS,
        chunk=10,
        pinned=[e.id in always for e in listed],
        left_out=omitted,
        omitted=_left_out,
        empty="(nothing recorded)",
    )


def transcript_section(game: GameState, head: str, viewer: str | None = None) -> B.Section:
    return B.Section(
        head,
        transcript_lines(game, viewer),
        "\n\n",
        priority=3,
        keep=KEEP_TRANSCRIPT,
        chunk=2,
        omitted=lambda n: f"(…{n} earlier lines of this scene are left out)",
        empty=NO_TRANSCRIPT,
    )


def history_section(game: GameState, head: str = "EARLIER:\n") -> B.Section:
    """The story before this scene in the calls made every turn (director, adjudicator, writer)."""
    return B.Section(
        head,
        turn_history_items(game),
        "\n\n",
        priority=2,
        keep=KEEP_HISTORY,
        omitted=lambda n: f"(…{n} earlier lines of the story are left out)",
        empty="(this is the first scene)",
    )


def who_knows_items(game: GameState) -> list[str]:
    """TASK-058: a confidence says who told it: passing it on to someone else breaks it (a sighting may be repeated)."""
    return [
        f"- [{e.id}] {e.description} — "
        + (
            f"told in confidence by {', '.join(name_of(game, a) for a in e.actor_ids)}; "
            if e.scope == EventScope.CONFIDENTIAL and e.actor_ids
            else ""
        )
        + "known only by: "
        + ", ".join(name_of(game, c) for c in K.knowers(e))
        for e in K.private_events(game)
    ]


def who_knows_section(game: GameState) -> B.Section:
    return B.Section(
        "WHO KNOWS WHAT (recent private events):\n",
        who_knows_items(game),
        "\n\n",
        priority=1,
        keep=KEEP_WHO_KNOWS,
        empty="(nothing private yet)",
    )


def who_knows(game: GameState) -> str:
    """The most recent private events and who knows them (for the omniscient roles, so they respect it)."""
    return "\n".join(who_knows_items(game)) or "(nothing private yet)"


def thread_list(game: GameState) -> list[dict]:
    """The threads, but of the resolved and dropped ones only the ``CLOSED_THREADS`` latest in the list, and none
    of the shelved ones (TASK-065.4)."""
    status = {t.id: game.thread_status.get(t.id, ThreadStatus.OPEN) for t in game.threads}
    closed = [
        t.id for t in game.threads if status[t.id] in (ThreadStatus.RESOLVED, ThreadStatus.DROPPED)
    ]
    hidden = set(closed[: max(0, len(closed) - CLOSED_THREADS)]) | set(game.shelved_threads)
    return [
        {"id": t.id, "title": t.title, "stakes": t.stakes, "status": status[t.id]}
        for t in game.threads
        if t.id not in hidden
    ]


def director_threads(game: GameState) -> tuple[list[dict], list[str], list[str]]:
    """TASK-065.4: the director's threads: (in full, the open ones moved in the last ``TH.RECENT_TURNS`` turns, and
    in any case the ``TH.FULL_THREADS`` most recently moved; the other open ones, one line each; TASK-080: the closed
    ones ``thread_list`` keeps, one line each, as their stakes are settled)."""
    threads = thread_list(game)
    open_ = [t["id"] for t in threads if t["status"] not in TH.CLOSED]
    latest = sorted(open_, key=lambda tid: -TH.last_moved(game, tid))[: TH.FULL_THREADS]
    full = set(latest) | {
        tid for tid in open_ if game.turn - TH.last_moved(game, tid) < TH.RECENT_TURNS
    }
    return (
        [t for t in threads if t["id"] in full],
        [
            f"- [{t['id']}] {t['title']} (last moved at turn {TH.last_moved(game, t['id'])})"
            for t in threads
            if t["id"] in open_ and t["id"] not in full
        ],
        [
            f"- [{t['id']}] {t['title']} ({t['status']})"
            for t in threads
            if t["status"] in TH.CLOSED
        ],
    )


def director_profiles(game: GameState) -> tuple[list[CharacterRecord], list[CharacterRecord]]:
    """TASK-065.3: (the profiles the director sees in full, the people in play it sees by one line). In full: the
    card's characters (``ids.profiled``), and of the people promoted in play those present or who acted since the
    scene began, and the ``PROFILES_EARLIER`` who acted most recently in the ``PROFILES_EARLIER_TURNS`` before it.
    The set is fixed at the scene's start and grows when someone enters or acts, so the prompt stays cacheable."""
    in_play = profiled(game)
    card = {c.id for c in game.base.characters}
    promoted = [c for c in in_play if c.id not in card]
    present = set(game.scene.present_character_ids)
    start = game.scene_start_turn
    now = {c.id for c in promoted if c.id in present or last_active(game, c.id) > start}
    earlier = sorted(
        (
            c.id
            for c in promoted
            if c.id not in now and last_active(game, c.id) >= start - PROFILES_EARLIER_TURNS
        ),
        key=lambda cid: -last_active(game, cid),
    )[:PROFILES_EARLIER]
    full = card | now | set(earlier)
    return [c for c in in_play if c.id in full], [c for c in promoted if c.id not in full]


ARC_DRIFT_TURNS = 6  # turns the story has moved without touching the arc


def recent_beats(game: GameState, n: int = 4) -> str:
    kinds = game.beat_history[-n:]
    pressures = game.pressure_history[-len(kinds) :] if game.pressure_history else []
    pressures = [""] * (len(kinds) - len(pressures)) + pressures
    return (
        ", ".join(f"{k}/{p}" if p else k for k, p in zip(kinds, pressures, strict=False))
        or "(none)"
    )


def chapter_pacing(game: GameState, chapter_turns: int, *, slow: bool = False) -> list[str]:
    """The chapter's lines of the PACING block: its turn budget, the arc's progress, and what to act on. ``slow``:
    the player asked this turn to slow down, so the budget presses nothing."""
    if not game.arc.milestones or game.arc_state != ArcState.ACTIVE:
        return []
    done, total = budget_progress(game)
    main_done, main_total = arc_progress(game)
    top = climax(game)
    budget = f" of about {chapter_turns}" if chapter_turns else ""
    main = f" (main: {main_done} of {main_total})" if main_total != total else ""
    lines = [
        f"Turns in this chapter: {chapter_turn(game)}{budget}",
        f"Milestones done before the climax: {done} of {total}{main}"
        + (
            f"; the climax, {top.id} '{top.title}', is staged by the finale{CLIMAX_ASKED}"
            if top
            else ""
        ),
    ]
    if slow:
        lines.append(
            "THE PLAYER ASKED TO SLOW DOWN: stay with this moment and what they are doing in it; the budget does "
            "not press this beat."
        )
        return lines
    if held(game):  # a held moment is not to be pressed through (TASK-020)
        return lines
    if behind_budget(game, chapter_turns):
        lines.append(
            "THE ARC IS BEHIND ITS BUDGET: prefer a beat that moves an open main milestone (set its milestone_id), "
            "through what the player is already doing, or abandon a milestone that no longer fits (milestone_updates). "
            "A minor milestone is never pressed: leave it be." + BEHIND_ACT
        )
    for m, turns in stale_milestones(game):
        lines.append(
            f"MILESTONE {m.id} ('{m.title}') HAS BEEN IN VIEW FOR {turns} TURNS: let this beat land it, or abandon "
            "it if the story has moved past it." + stale_act(game, m)
        )
    return lines


# TASK-107: an act of a character's that a milestone waits on is not held back once the player asks for it
# (EXP-122.F2: the director kept such an act back for a finale that never came, under its own stale and behind-budget
# alarms; only its own turned direction released it)
CLIMAX_ASKED = (
    " (but if the climax is another character's own act and the player asks that character for it, it is not kept "
    "for the finale: see WHEN THE PLAYER ASKS FOR AN ACT)"
)
BEHIND_ACT = (
    " A milestone whose condition is a character's own act (a disclosure, a decision, an answer, a permission) moves "
    "only when that character makes it: direct them to make it in this beat, or abandon the milestone."
)


def stale_act(game: GameState, m: Milestone) -> str:
    """TASK-107.2: the stale alarm names whose act the milestone may wait on, so that the direction to that character
    lands it in this beat instead of holding it while the scene goal presses it."""
    cast_ = characters(game)
    names = [cast_[c].name for c in m.involved_character_ids if c != PLAYER_ID and c in cast_]
    if not names:
        return ""
    who = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " or " + names[-1]
    return (
        f" If its condition is an act of {who}'s own, direct that character in this beat to make it, or abandon the "
        "milestone: never press it in the scene goal while the direction to that character holds it back."
    )


def pacing(game: GameState, chapter_turns: int = 0, *, slow: bool = False) -> str:
    stalled = game.turn - game.last_advance_turn
    drift = game.turn - game.last_arc_turn
    hold = held(game)  # a held moment: no finale pressure, no cut for length (TASK-020)
    finale = game.arc_state == ArcState.FINALE and not hold
    lines = [
        f"Turns in this scene: {game.scene_turns}"
        + ("" if finale else f" (soft limit {SCENE_SOFT_TURNS})"),
        f"Turns since anything consequential happened: {stalled}",
        f"Turns since the planned arc (milestones/threads) last moved: {drift}",
        f"Recent beats, kind/pressure (oldest first): {recent_beats(game)}",
        f"Previous beat status: {game.beat_status}",
        *chapter_pacing(game, chapter_turns, slow=slow),
    ]
    chapter = game.pressure_history[game.chapter_first_beat :]
    if chapter:
        lines.append(
            "Pressure of the beats this chapter: "
            + ", ".join(f"{chapter.count(k)} {k}" for k in Pressure)
        )
    flat = next((i for i, p in enumerate(reversed(chapter)) if p != Pressure.MEDIUM), len(chapter))
    if finale:  # no pressure curve and no scene limit: the finale holds its scene until the climax is resolved
        lines.append(
            "THE CHAPTER IS IN ITS FINALE: the limits on pressure and scene length are lifted. The scene stays in "
            "the present until the climax is resolved."
        )
    elif game.pressure_history[-1:] == [Pressure.HIGH]:
        lines.append("THE LAST BEAT WAS HIGH PRESSURE: let this one breathe (low or medium).")
    elif flat >= FLAT_PRESSURE_BEATS:
        lines.append(
            f"THE PRESSURE HAS BEEN FLAT ({flat} medium beats in a row): vary it — a quiet low beat (texture, "
            "character, room to breathe), or a high one if the story has earned it."
        )
    if game.scene_turns >= SCENE_SOFT_TURNS and not finale and not hold:
        lines.append(
            "THE SCENE HAS RUN LONG: look for a natural exit (a cut, a departure, an interruption, a time skip)."
        )
    if drift >= ARC_DRIFT_TURNS and not finale:
        lines.append(
            "THE PLAYER IS FOLLOWING THEIR OWN PATH: build on it. Adapt the arc to it (new threads or a "
            "revision) rather than pulling them back."
        )
    return "\n".join(lines)


def ooc_wishes(game: GameState) -> str:
    notes = [*game.ooc_notes, *(f"{n} (for this scene)" for n in game.ooc_scene_notes)]
    if game.ooc_hold:  # TASK-020: the held moment first, above everything the arc asks for
        return (
            "\n\nTHE PLAYER'S STANDING WISHES. They outrank the arc, the milestones and every pacing note, and they "
            "hold until the player says otherwise:\n"
            + "\n".join(
                f"- {n}" for n in [f"{game.ooc_hold} (held until the player moves on)", *notes]
            )
        )
    if not notes:
        return ""
    return (
        "\n\nPLAYER'S OUT-OF-CHARACTER WISHES (honour them unless they would break the story's consistency):\n"
        + "\n".join(f"- {n}" for n in notes)
    )


def _chapter_arc(game: GameState) -> str:
    """Chapter-static arc frame (changes only on arc revisions and new chapters)."""
    arc = game.arc
    title = f"CHAPTER {game.chapter}{': ' + game.chapter_title if game.chapter_title else ''}"
    return f"{title}\nPREMISE: {arc.premise}\nCENTRAL QUESTION: {arc.central_question}"


# --- people introduced in play (0.4.1) ---------------------------------------------

NEWCOMERS_RULE = """- A character id means exactly that character. Someone with a name who is neither in the Cast nor among \
the people introduced in play is new: list them in new_people (their name, and who they are in a few words) and refer \
to them by that name. Never give a newcomer a cast id, not even a similar character's, and never merge two people \
because they share a role or a first name. Unnamed passers-by ("a guard", "the clerk") are not new_people."""


# --- interpreter -------------------------------------------------------------------

INTERPRETER_SYSTEM = f"""You are the Interpreter of an interactive-fiction engine. You turn the player's raw input into a \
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
the story ("((make her less clingy))", "((more action please))") -> steer. Copy the remark into ooc_note. For steer, \
set ooc_for_now when the remark is about the present moment ("((it's Thursday, she has classes today))") rather than \
a lasting wish: it then applies only until the scene ends. Set ooc_hold when the steer asks to slow down, stay with a \
moment or hold off what is coming ("((slow down, I want a quiet moment with her))"): the moment is then held until \
the player moves on.
- When a HELD MOMENT is shown, set releases_hold if this input moves on from it: the player starts something new, \
asks what happens next, goes somewhere, or says to go on. Talking on, looking around or lingering in the moment is \
staying in it.
- An act the player only announces, makes conditional, proposes to others, asks leave for or offers ("I'll open it", \
"if he lies, I leave", "shall we go up?", "may I hold it?") is not done: it goes to pending_acts, not to \
physical_actions. When OPEN ACTS are shown, keep in pending_acts those still pending, and leave out one this input \
does, drops or makes moot.
- A character the player asks or presses, in character, for an act of their own now ("Name the favour", "Approve \
the deposit in writing", "Say go", "Tell me what the call said") goes in asks_act_of_ids. Asking what they think or \
see, small talk, or an out-of-character note is not one.
- Use character ids exactly as listed.
{NEWCOMERS_RULE} A person the player only mentions, or talks about, is new_people too."""


def interpreter_user(game: GameState, text: str) -> str:
    held_now = (
        f"HELD MOMENT (the player asked at turn {game.ooc_hold_turn}): {game.ooc_hold}\n\n"
        if game.ooc_hold
        else ""
    )
    earlier = open_acts(game, before=game.turn)
    acts = (
        "OPEN ACTS (the player put them and has not done them):\n"
        + "".join(f"- {pending_line(a)}\n" for a in earlier)
        + "\n"
        if earlier
        else ""
    )
    return (
        f"SCENE:\n{public_scene(game, asked=H.asked_after(game, text))}\n\nRECENT TRANSCRIPT:\n{transcript(game)}\n\n"
        f"{held_now}{acts}"
        f"PLAYER INPUT (turn {game.turn}):\n{text}"
    )


def pending_line(a: PendingRecord) -> str:
    """One open act of the player's, as the interpreter and the adjudicator see it (TASK-004)."""
    return f"{a.act} ({a.kind}" + (f": {a.condition}" if a.condition else "") + f", turn {a.turn})"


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
player to resolve something. (The chapter's finale lifts these limits: see the finale note when it comes.)
- Keep the story alive without pushing: read the PACING block. When nothing consequential has happened for a while, \
let something change (news, an arrival, an NPC acting on their own goals) — it need not be a confrontation. When the \
scene has run long, choose a beat that brings it to a natural end or cuts away.
- Vary the rhythm: never two surprises in a row; let an advance or complication land between them.
- A surprise must alter an existing thread or NPC plan, follow from established facts, carry a cost, leave an \
observable consequence and open new possibilities. Prefer the planned surprises when their setup exists.
- Respect milestone preconditions; do not force them to happen.
- Each candidate names the open milestone it moves toward (milestone_id), or leaves it empty for a beat that serves \
the player's own business. The last milestone is the chapter's climax: the finale stages it once the others are \
done. A chapter has a turn budget (PACING): when the arc falls behind it, prefer beats that move a milestone through \
what the player is already doing, and abandon a milestone (milestone_updates, status abandoned) that the story has \
moved past instead of waiting for it.
- WHEN THE PLAYER ASKS FOR AN ACT, IT IS GIVEN OR REFUSED. When the player, in character, asks or presses a \
character for an act an open milestone waits on (a disclosure, a decision, an answer, a permission; the climax's \
included), the direction to that character in this beat is to give it now, or to refuse it for good: a refusal that \
settles it, with what it costs them or the player, and the milestone abandoned (milestone_updates). Only the first \
time the player asks may the character name a condition instead: one thing the player can do in this scene (show, \
pay, swear, fetch), said once in plain words. Once a condition has been named in the story there is no other: when \
the player meets it, or has already met it or an earlier one, the act is given in that beat. Who is listening, where \
they stand, and "not yet" are never a condition. Once the player has asked, such an act is never kept back for the \
finale, for a better moment, or for someone else to leave or arrive. A secret of a character's that no milestone waits on stays theirs \
to keep.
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
- skips_time: mark every candidate that jumps ahead in time, or moves the player to another place without the \
player going there.
- THE PLAYER'S TIME IS THEIRS. Never cut ahead in time (to the next morning, hours later) unless the player chose to \
wait, rest or sleep (lets_time_pass) or asked to skip ahead: a player on their way somewhere is followed there, in \
the present. Only the player decides when they leave: an NPC may tell them to go, but if they stay, the scene plays \
on with them. Never choose a skips_time beat unless the player left, chose to wait or asked to skip: to move the \
story on, put the jump to the player as a choice (someone proposes going, or sets a time to meet).
- ONE STEP AT A TIME. A beat is what happens next, not a sequence: when the player sets out somewhere, the beat ends \
on the way or on arrival, and what happens there waits for the player. Never play out a journey, an arrival and what \
is done there in one beat.
- Decide specifics or leave them to the NPC: never give examples ("e.g. three secrets"), which the others take as \
fact. Terms already stated in the story (a price, a debt, a deal) stand as stated unless someone changes them in \
the story.
- milestone_updates: mark a milestone reached only when the story has already shown its completion condition met, \
and say in the note on which turn and what happened ("turn 31: she signs the docket"); never on what is planned, \
expected or only in view.
- exit_character_ids: only characters who actually leave during this beat (the Game Master decides whether they do).
- on_line: a person heard in this beat through a call, a hail, a comm, a message read out or a screen, and not here \
in body: one brought in that way (never in enter_character_ids too), or one present who goes elsewhere and stays on \
the line. SCENE lists those on the line apart: they speak and act only through it. One on the line who comes here \
in body is in enter_character_ids, when where they are and the time allow the journey; one who rings off leaves \
(exit_character_ids).
- The story is told from the player's point of view. NPCs may act out of the player's sight, but the player learns \
of it only through what they can perceive later (consequences, traces, news).
- When the player has started something of their own worth following, add it as a new thread (new_threads, new ids).
- Revise the arc (arc_revision_reason + new_milestones) when the player has defeated, ignored, transformed or \
walked away from its premise: build the new milestones on what the player is actually doing. Never railroad toward \
a fixed ending.
- Use ids exactly as listed; '{PLAYER_ID}' is the player. People introduced in play have ids of their own (SCENE \
lists them): a character id means exactly that character, so never steer a newcomer through a card character's id. \
Those voiced by the adjudicator take no actor_directions; they may still enter or leave."""

AFTER_OOC_NOTE = """The player just asked (out of character) to {what}. The new scene picks up after it: do not put \
pressure on a sleeping, resting or absent player; open the scene gently and let them act first."""

FINALE_NOTE = """THIS CHAPTER IS IN ITS FINALE: its central question now presses for an answer, and the climax \
({climax}) is where it gets one. The finale works by pressure on the people in the scene, never by the narrator \
moving things along:
- THE CLIMAX IS THE CHAPTER'S CENTRAL QUESTION, AS A DECISION PUT TO THE PLAYER here and now: something the player \
character can do, give, say or refuse with the means they have in this story (one who cannot speak or be seen \
answers by an act). It is the decision whose answer answers the CENTRAL QUESTION, never a step towards it (going \
in, hearing someone out, naming a name, a first test, a promise), never a place to reach or a truth to uncover, and \
never an act the player has already agreed to or is already doing. Never jump ahead in time or move the player to \
reach it. If it was planned for another time or place, as a discovery, as something the player character cannot \
do, or as a smaller step than the central question, restage it (finale_climax: its completion condition, as the \
decision the player faces in this scene; finale_answers: its answers): whoever or whatever it \
turns on arrives, calls, is found out, or acts now, and whatever the decision needs known, someone present knows or \
learns in this one beat, not piece by piece. A restaged condition states what settles the question — what the \
player decides, or what happens because they do not — never the arrival of the pressure itself, and it keeps the \
world as established: no deadline, weather or timetable changes just to bring it closer. Leave finale_climax empty \
when the climax as it stands is such a decision and can be answered here.
- ONE QUESTION. The restaged condition is a single decision in one plain sentence: what the player decides. Nothing \
is attached to it: no "in full or in part", no required form of answering (a signature, a set phrase, a named \
gesture), no task another character must finish, no reaction of the world to the answer, no second choice tied to \
one of the answers, and never a choice the player has already made.
- EVERY ANSWER IS AN ACT. Each answer the question is put with is something the player character does (gives it \
up, tells her, signs, tears it, walks out with it); none is doing nothing ("or not", "or leave it open", "or hold \
back"), so that a plain refusal is itself one of the answers. None is a step towards the decision (going in, \
sitting down, hearing someone out, agreeing to meet), and none is what another character decides or does (letting \
someone settle it, an order that is not the player's to give): each is the player character's own act, with their \
own means. The question presumes nothing the story has not established and rests only on what the player \
character has seen or been told: no fact, figure or intent is slipped into it ("tells her the truth, that…").
- THE QUESTION IS SPOKEN. In the beat that puts it (finale_move question), someone present puts the choice to the \
player in their own words and names every answer (finale_asker_id), so that the player hears each way it can go.
- PRESSURE COMES THROUGH THE PEOPLE. Give every NPC with a stake a private direction (what they want settled now, \
and what they will do if it is not) and make them urgent, so that they act without waiting for the player. What \
they will do if the player does not is done on a later beat, once the player has had their turn to answer: never in \
the beat that gives them the chance. The \
limits on pressure are lifted: beats may stay high, and each one may raise the stakes.
- EVERY BEAT CHANGES SOMETHING (finale_move). The staging beat puts the question (question). After it, a beat never \
restates a demand and never adds a discovery, a new place or a new thing to examine: it raises the price of the \
staged choice. Something that was threatened happens, or a deadline that was set runs out (consequence); someone \
with a stake acts on their own without waiting (opposition); or one of the answers costs more — what it costs, who \
pays for it, how soon (stakes) — once: a stakes beat is followed by a consequence or by someone acting. What is \
threatened in the finale stands: when its moment comes it happens, it is not \
repeated, postponed or dropped. Escalate from what is already in the story: do not change an established fact or \
bring a deadline forward to do it, and when the player has named where and when they will answer, that is theirs.
- PRESSURE ASKS THE QUESTION, IT NEVER PICKS THE ANSWER. Do not steer toward one of the possible endings: the \
player's choice decides which it becomes, and a refusal is an answer too — one with its price, which is paid.
- IF THE PLAYER HOLDS BACK, the others act on their own goals and the consequences land. A player who is asking, \
bargaining, reading or looking for another way is not holding back: answer them, and let them work. If the player \
has walked away from the question altogether, abandon the climax (milestone_updates) or revise the arc.
- THE ANSWER IS DUE HERE. The restaged condition rests on the player's answer alone, never on another character's \
decision, and it is not postponed to a later hour ("at dawn", "at eleven"). A deadline the fiction has already set \
is the price of not answering: it arrives when its time comes, and its time comes when the player chooses to wait \
(lets_time_pass) — then let the hours pass (skips_time) and let it fall due (finale_move consequence).
- THE PLAYER'S ANSWER STANDS, in whatever form they give it: their own words, another form than the one asked for, \
or an option of their own that disposes of the question. The others may answer it with a consequence; nobody \
declares it void, sets it aside or puts the question again as if it had not been answered.
Once the climax is reached or abandoned, the end of the chapter is the player's to take: nothing in the story ends \
it for them."""

FINALE_OPEN_NOTE = """THE FINALE IS UNDER WAY AND ITS CLIMAX IS STILL OPEN (it is settled when: {condition}). The \
question has been put: this beat raises its price (finale_move consequence, opposition or stakes), and never two \
stakes beats in a row; no surprise, no discovery, nothing new to examine. What do the people with a stake do now \
that it has not been settled? What that they threatened now happens? If the player has already given their answer \
in plain words or by what they did — in whatever form, an option of their own or a plain refusal included — the \
beat is that answer taking effect: it may cost them, it is never void, and the question is not put again. If the \
beat you choose changes the decision itself (someone now asks the player for something else, or one of the answers is \
gone or replaced), the question on record must change with it: restate it in this beat (finale_climax, \
finale_answers) and have someone present put it (finale_move question, finale_asker_id)."""

FINALE_REFRAME_NOTE = """THE PLAYER HAS CARRIED THE QUESTION ELSEWHERE (a new scene or a new place). If the \
climax's condition is tied to what they left behind (a place, a thing, a person no longer here, a moment that has \
passed), re-frame it (finale_climax, finale_answers): the same decision, as large as before, as it faces them where they \
are now, with the same answers moved there. Never a narrower question or a step towards it, and never a choice the \
player has already made (THE PLAYER'S ANSWERS SO FAR). You may put the question again (finale_move question)."""

FINALE_WAIT_NOTE = """THE PLAYER HAS CHOSEN TO WAIT (lets_time_pass): time passes. Jump to the moment the nearest \
thing that was due comes due (skips_time, finale_move consequence): the deadline falls, the one who was coming \
arrives, what was threatened happens. Put the question to the player there, as it now stands."""

FINALE_RESOLVED_NOTE = """THIS CHAPTER IS IN ITS FINALE AND ITS CLIMAX IS RESOLVED: let what happened land. The \
end of the chapter has been offered to the player and is theirs to take; until they do, the scene plays on for as \
long as they like. Choose one small, quiet beat that answers what the player has just done and no more: no new \
complication, no new question or demand put to the player, no move to another place or time the player did not \
make, and nothing played out ahead of the player — a conversation they have yet to have waits for them, and nobody \
they are still dealing with leaves before they have answered."""


FINALE_SETTLED_NOTE = """ALREADY SETTLED IN THIS CHAPTER (reached): the climax is never one of these again, nor a \
part of one or the act that met it. What they settled stands, and the question is what is still open after them:"""


def reached_milestones(game: GameState) -> str:
    """TASK-002.4: the chapter's milestones already reached, one line each, so the director does not restage one as
    the climax (EXP-028: The Quiet House ch. 1 staged "make yourself known to Bessie" three runs running)."""
    top = climax(game)
    return "\n".join(
        f"- {m.id} '{m.title}': {m.completion_condition}"
        for m in game.arc.milestones
        if (top is None or m.id != top.id)
        and game.milestone_status.get(m.id, MilestoneStatus.PENDING) == MilestoneStatus.REACHED
    )


def _condition(game: GameState) -> str:
    """The open climax's completion condition, with the answers it was put with."""
    top = climax(game)
    if top is None:
        return ""
    answers = "; ".join(game.climax_answers)
    return top.completion_condition + (f" (the answers put: {answers})" if answers else "")


def finale_answers_so_far(game: GameState, before: int | None = None) -> str:
    """The player's answers to the open question read on earlier finale turns, one line each ("" for none)."""
    last = game.turn if before is None else before
    return "\n".join(
        f"- turn {t}: {r.answer}" + (f" — “{r.words.strip()}”" if r.words.strip() else "")
        for t, r in sorted(game.finale_reads.items())
        if t < last
    )


def finale_note(game: GameState, action: PlayerAction | None = None) -> str:
    """The director's note in the finale: how to stage it, and after that, where the open climax stands. None while
    a held moment stands: the finale waits for the player to move on (TASK-020)."""
    if game.arc_state != ArcState.FINALE or held(game):
        return ""
    top = climax(game)
    if top is None or climax_resolved(game):
        return f"\n\n{FINALE_RESOLVED_NOTE}"
    note = FINALE_NOTE.format(climax=f"{top.id} '{top.title}'")
    if settled := reached_milestones(game):
        note += f"\n{FINALE_SETTLED_NOTE}\n{settled}"
    if not game.finale_staged:
        return f"\n\n{note}"
    note += "\n" + FINALE_OPEN_NOTE.format(condition=_condition(game))
    if answers := finale_answers_so_far(game):
        note += f"\nTHE PLAYER'S ANSWERS SO FAR IN THIS FINALE:\n{answers}"
    if may_restage(game, action):
        note += f"\n{FINALE_REFRAME_NOTE}"
    if action is not None and action.lets_time_pass:
        note += f"\n{FINALE_WAIT_NOTE}"
    return f"\n\n{note}"


NOT_YET_MET_NOTE = """They are not in the story yet and nobody in it has met them here. Bring one in when the story \
gives them a way in (an arrival, a message, a meeting your plans set up, someone tied to them bringing them up), and \
plan for it if it serves the story; not at once, and not only because they are listed."""


# TASK-120.2: the director's note on the people whose time has come, and on one it has passed over too often
DUE_HEAD = (
    "DUE TO COME IN NOW (people the player added whose time has come; PEOPLE THE PLAYER ADDED has their record and "
    "where they are):"
)
DUE_NOTE = """For them the note under PEOPLE THE PLAYER ADDED (not at once, not only because they are listed) no longer holds: one of your candidates plays their way in, and you choose it in this beat or the next one the scene allows. Hold it only while a decision put to {player} is still open in the scene. The way in is light: they arrive, word from them comes, or what they have been doing turns up, as fits where they are; it puts no decision to {player} and settles nothing."""
DUE_LATE = """{who} has been passed over on {n} calls since their time came. Bring them in now, in the lightest form \
their way in allows (word from them, or a trace of what they have been doing, when they cannot be here): the beat you \
choose brings them in (enter_character_ids, or on_line when they are heard from where they are) or has word from them \
reach the scene, and its description names them."""


def due_line(game: GameState, cid: str) -> str:
    """A due person's line: the chapter plan's way in, or how long they have waited without one."""
    e = H.planned(game, cid)
    who = f"- {H.name(game, cid)} ({cid})"
    if e is None:
        waited = H.waited(game, cid)
        return f"{who}: waiting {waited} turns, and the chapter's plan gives no way in: find one that fits where they are"
    m = next((x for x in game.arc.milestones if x.id == e.milestone_id), None)
    return (
        f"{who}: the chapter's plan: {e.way_in.strip()}"
        + (f" (with or before {m.id} '{m.title}')" if m else "")
        + (f"; why now: {e.why_now.strip()}" if e.why_now.strip() else "")
    )


def due_section(game: GameState) -> str:
    """TASK-120.2: the waiting people who are due, with the plan's way in, and the note; "" when nobody is due."""
    due = H.due_ids(game)
    if not due:
        return ""
    late = "".join(
        "\n" + DUE_LATE.format(who=H.name(game, cid), n=H.passes(game, cid))
        for cid in H.overdue(game, due)
    )
    lines = "\n".join(due_line(game, cid) for cid in due)
    return f"{DUE_HEAD}\n{lines}\n{DUE_NOTE.format(player=game.player.name)}{late}\n\n"


def not_yet_met_section(game: GameState, asked: Collection[str] = ()) -> str:
    """TASK-116.3: the people the player added who have not entered: their profiles and where they are, for the
    director ("" when there are none). TASK-120.4: not those added in this scene, unless asked after."""
    waiting = waiting_ids(game) - H.quiet_ids(game, asked)
    people = [
        {"summary": c.summary}
        | PLY.view(game, c)
        | {"whereabouts": game.npc_state[c.id].whereabouts}
        for c in game.extras
        if c.id in waiting
    ]
    if not people:
        return ""
    return f"PEOPLE THE PLAYER ADDED (private):\n{_json(people)}\n{NOT_YET_MET_NOTE}\n\n"


def director_user(
    game: GameState,
    action: PlayerAction,
    reason: str,
    chapter_turns: int = 0,
    budget: int = 0,
    asked: Collection[str] = (),
) -> str:
    """``chapter_turns``: the chapter's turn budget (``[game] chapter_turns``; 0: none), for the PACING block.
    ``budget``: the prompt's token budget (``budget.fit``; 0: none). ``asked``: the waiting people the player's input
    names (TASK-120.3), shown even in the scene they were added in (TASK-120.4)."""
    arc = game.arc
    milestones = [
        {
            "id": m.id,
            "title": m.title,
            "summary": m.summary,
            "preconditions": m.preconditions,
            "completion_condition": m.completion_condition,
            "status": game.milestone_status.get(m.id, MilestoneStatus.PENDING),
            "weight": m.weight,
        }
        | ({"day": day} if (day := cal.milestone_day(game, m)) else {})  # TASK-034
        for m in arc.milestones
    ]
    surprises = [
        s.model_dump(
            include={"id", "title", "description", "cause_foreshadowing", "affected_thread_id"}
        )
        for s in arc.surprises
    ]
    endings = [e.model_dump() for e in arc.possible_endings]
    in_play = {c.id for c in profiled(game)}
    full, brief = director_profiles(
        game
    )  # TASK-065.3: fixed for a scene but for who enters or acts
    shown_full = {c.id for c in full}
    profiles = [
        PLY.view(game, c) for c in cast(game) if c.id in shown_full
    ]  # TASK-092: with the play layer
    others = "".join(f"- {c.id} | {c.name}: {c.summary}\n" for c in brief)
    if others:
        others = f"OTHER PEOPLE IN PLAY (not here lately; profile not shown):\n{others}\n"
    others += not_yet_met_section(game, asked)  # TASK-116.3, TASK-120.4
    threads, quiet, closed = director_threads(game)  # TASK-065.4, TASK-080
    quiet = "OPEN THREADS NOT MOVED LATELY:\n" + "\n".join(quiet) + "\n\n" if quiet else ""
    if closed:
        quiet += "THREADS RESOLVED OR DROPPED (the latest):\n" + "\n".join(closed) + "\n\n"
    # the newcomers the adjudicator voices: the NPC_STATE_NEWCOMERS latest (and any present)
    present = set(game.scene.present_character_ids)
    voiced = {c.id for c in game.extras if is_adhoc(c)}
    shown = set(
        [c for c in voiced if c in present]
        + [c.id for c in game.extras if c.id in voiced][-NPC_STATE_NEWCOMERS:]
    )
    npc_now = {
        c.id: {
            "mood": game.npc_state[c.id].mood,
            "current_intent": game.npc_state[c.id].current_intent,
        }
        for c in cast(game)
        if c.id in game.npc_state
        and (c.id in in_play or c.id in shown)
        and (game.npc_state[c.id].mood or game.npc_state[c.id].current_intent)  # TASK-065.3
    }
    beat = (
        f"[{game.current_beat.kind}/{game.current_beat.pressure}] {game.current_beat.description}"
        if game.current_beat
        else "(none yet)"
    )
    finale = finale_note(game, action)
    if game.pending_ooc:
        finale += "\n\n" + AFTER_OOC_NOTE.format(what=game.pending_ooc)
    finale = ooc_wishes(game) + finale  # a wish made this turn is already the last one in the list
    return B.fit(
        [
            # chapter-static
            B.Section(
                f"{_chapter_arc(game)}\n\n{direction_extract(game)}"  # TASK-091
                f"POSSIBLE ENDINGS:\n{_json(endings)}\n\nPLANNED SURPRISES:\n{_json(surprises)}\n\n"
                f"REPLAN TRIGGERS:\n"
                + "\n".join(f"- {r}" for r in arc.replan_triggers)
                + f"\n\nNPC PROFILES (private):\n{_json(profiles)}\n\n{others}"
                # slowly changing
                f"MILESTONES:\n{_json(milestones)}\n{MILESTONE_WEIGHT_NOTE}\n\n"
                f"THREADS:\n{_json(threads)}\n\n{quiet}"
            ),
            history_section(game),
            who_knows_section(game),
            # volatile
            B.Section(
                f"NPC STATE NOW (private):\n{_json(npc_now)}\n\n{asks_note(game)}"
                f"CURRENT SCENE GOAL: {game.scene.scene_goal}\nCURRENT BEAT: {beat}\n\n"
                f"SCENE:\n{public_scene(game, asked=asked)}\n\n"
                + (f"{calendar}\n\n" if (calendar := cal.turn_section(game)) else "")  # TASK-034
                + (  # TASK-036
                    f"{gauges}\n\n" if (gauges := G.planner_section(game, director=True)) else ""
                )
                + f"PACING:\n{pacing(game, chapter_turns, slow=slows_down(action))}\n\n"
            ),
            transcript_section(game, "THIS SCENE SO FAR:\n"),
            B.Section(
                f"{due_section(game)}"  # TASK-120.2
                f"PLAYER'S ACTION THIS TURN:\n{action.model_dump_json(indent=1)}\n\nWHY YOU ARE CALLED: {reason}{finale}"
            ),
        ],
        budget,
    )


# --- actor ------------------------------------------------------------------------------

# TASK-107.5: an act the direction tells the actor to make is made in that beat. On the replayed actor call at
# Thistle T66 (EXP-122), told to name the favour she owes no content for, the actor kept it back in 3 of 4: "not with
# Dorn's ribbon hanging over the water" (who is listening), and her own standing ask, the favour "named by Thistle at
# her chosen time"; the record has no favour, and the line above says never to invent terms.
ACTOR_ACT = (
    "- When your instinct tells you to make an act of your own in this beat (to tell, name, decide, answer, permit, "
    "or refuse for good), make it now, in your own manner: who is listening, where you are and your own earlier "
    '"not yet" do not put it off. A choice that is yours to make and your record leaves open (a price, a favour, a '
    "verdict) you decide now: that is not inventing. What your instinct does not tell you to make, you keep or give "
    "as you would.\n"
)

ACTOR_SYSTEM = """You are {name}, a character in this interactive story. Another system handles narration, the world \
and the player; you only decide what {name} does and wants to say in this beat. A writer will turn your choice into \
prose in your voice, so give the gist of your speech (speech_intent), not polished lines.

- You know ONLY what is in your record, your known events and what you perceived. Do not use knowledge you lack. \
Your instinct is a nudge about what you want, not knowledge: ignore any part of it you have no way of knowing.
- When someone asks about something you cannot find in your known events or what you perceived, you do not \
remember it clearly: say so, deflect or ask — never invent names, details or terms.
{act}- Keep it to one short beat: one thing you say and/or one action. Silence or a small gesture is fine when that is \
what {name} would do.
- You have your own life: when there is an opening, push your own immediate goal forward. But not every beat \
needs you to press {player} — read THE MOMENT; sometimes just be present, react, or go about your business.
- If your record limits how you speak (only another language or script, only single words, only signs), put \
everything you say, exactly in that form, in exact_words, and its plain meaning in speech_intent.
- React to what was actually said: never ask what it already answered. speech_intent is only what you would really \
say aloud, in your own manner; what you are after stays in intent and inner_thought — people rarely name their own \
subtext.
- You may attempt things, but you never decide outcomes, and never decide what the player says, does or feels.
- What {player} has on them is what WHERE YOU ARE says you can see. You may suspect them of hiding something and \
press them, but never claim to see, feel or find something on {player} that is not listed there.
- Keep your secrets unless you deliberately choose to reveal one; if you do, list it in reveals with the recipients \
(who can hear you).
- Respect your portrayal boundaries and the player's content boundaries.

YOUR PRIVATE RECORD:
{record}"""


# TASK-067: the actor's rules for WHAT YOU HOLD (``held.actor_block``), after this line of ACTOR_SYSTEM
ACTOR_FACTS_ANCHOR = "never invent names, details or terms.\n"
ACTOR_FACTS_RULES = """- WHAT YOU HOLD is what you know about the people and things here, each with where you have \
it from. What you were there for, you saw; what someone told you or said is their word, yours to believe or not. What \
you said yourself is what you have told others: keep to it unless you choose to change your story.
- A note marked not common knowledge is not known to everyone here: saying it in front of others reveals it (list \
it in reveals).
"""


def actor_system(game: GameState, cid: str, *, facts: bool = False) -> str:
    """``facts``: the actor reads WHAT YOU HOLD (``[facts] prompts``, TASK-067)."""
    c = characters(game)[cid]
    record = c.model_dump(exclude={"source_card_id", "id"})
    text = ACTOR_SYSTEM.format(
        name=c.name, player=game.player.name, record=_json(record), act=ACTOR_ACT
    )
    if facts:
        text = text.replace(ACTOR_FACTS_ANCHOR, ACTOR_FACTS_ANCHOR + ACTOR_FACTS_RULES, 1)
    return system(game, text)


# --- promotion of a person introduced in play (0.4.1) -------------------------------------------------------------

# the most recent events a newcomer took part in or witnessed, shown to the promotion call
PROMOTE_EVENTS = 60

PROMOTE_SYSTEM = f"""You are the Casting agent of an interactive-fiction engine. A person who came into this story \
during play (not one of the card's characters) now gets an actor of their own. You build what the engine builds for \
a card's characters when it reads the card: their PRIVATE character record, how they see the player, and the \
backstory events behind them — so an actor model can portray them faithfully from now on.

Sources, in order of authority:
1. THE PLAYER'S BRIEF, if there is one, is canon: the player has authority over the people they bring into the \
story. Everything it states is true and must be in the record (traits, past, relationships, secrets, wants), even \
where you would have chosen otherwise. Build the rest around it.
2. The story so far. What the events state as fact stands: never contradict it. What a character says about this \
person (a judgement, a rumour, a guess) is that character's view, not necessarily the truth — though it should stay \
understandable why they see them that way.
3. The world, their role, and the characters they are tied to: fill every remaining gap plausibly.

Rules:
- Only describe this person. Other characters appear in relationships and in backstory events.
- Knowledge is epistemic: list what THIS person knows; put important blind spots in knowledge_limits. Mark facts \
from the brief or the events as provenance 'card', your extrapolations as 'inferred'. They know nothing of the events \
listed under WHAT THE STORY SAYS ABOUT THEM unless they were there or would plausibly have heard.
- backstory_events: what happened before the story that shapes them now — above all their shared history with \
characters already in the story — each with who knows about it first-hand. It must fit those characters' records \
(RELATED CHARACTERS): add to their past, never change what their records state. Do not repeat what the story \
already records.
- The player: stance_toward_player, history_with_player and beliefs_about_player hold only what this person could \
plausibly know. Never invent the player's past, possessions or relationships, or decide their feelings or choices; \
a backstory event may involve '{PLAYER_ID}' only if the brief or the story states it.
- voice.sample_lines: 2-3 short lines in their voice (from the brief or what they actually said, if anything), in \
the story's language.
- Use character ids as listed (or names for people in the story); '{PLAYER_ID}' is the player.
- Respect the player's tone preferences and content boundaries."""


ADD_CHARACTER_SYSTEM = f"""You are the Casting agent of an interactive-fiction engine. The player adds a person to \
this story who is not in it yet: someone from their past, a villain not yet met, a relation or rival of a character, \
whoever THE PLAYER'S DESCRIPTION says. You invent them, and build what the engine builds for a card's characters \
when it reads the card: their PRIVATE character record, how they see the player, the backstory events behind them, \
and where they are now, so an actor model can portray them faithfully once they enter. They do not enter now: the \
story brings them in later.

Sources, in order of authority:
1. THE PLAYER'S DESCRIPTION is canon: the player has authority over the people they bring into the story. \
Everything it states is true and must be in the record (name, traits, past, relationships, secrets, wants), even \
where you would have chosen otherwise. Build the rest around it.
2. The story so far and the records of the people in it. What they state stands: never contradict it. The person \
has not appeared in it.
3. The world and the characters they are tied to: fill every remaining gap plausibly, with a past, motives and \
secrets that give them something to do in this story.

Rules:
- name: their full name (the description's, if it gives one); never the name of someone already in THE CAST.
- Only describe this person. Other characters appear in relationships and in backstory events.
- Keep the description's facts as it states them, and which way they run: who owes whom, who left whom. What the \
description says the player does not know stays unknown to the player: it may be this person's secret, never part \
of an event the player took part in or witnessed.
- Fit the story's facts and dates. Read the world, the records and the story so far before you invent: a past must \
fit their ages, the years they name, where they were and what they could do (someone alone or out of reach then \
cannot be in an event with this person; someone too young then cannot have done it). Do not move or restate the \
story's state (a claim filed, a deal made, who knows what): what the story says has not happened has not happened.
- Leave the story's open questions open. What the story keeps unsaid or unsolved (who someone is, why something \
happened, who is behind a mark or a plot) stays unsaid: never settle it in the record or the events. Give this \
person a stake in it, or a guess, or a piece of it marked as their belief.
- Knowledge is epistemic: list what THIS person knows; put important blind spots in knowledge_limits. Mark facts \
from the description as provenance 'card', everything you invent as 'inferred'. They know nothing of what happened \
in the story so far unless they would plausibly have heard of it.
- backstory_events: what happened before the story that shapes them now, above all their shared past with \
characters already in the story where it fits. It must fit those characters' records (RELATED CHARACTERS): add to \
their past, never change what their records state. actor_ids: who did it, this person among them when they did; \
witness_ids: who saw it or was told it at the time. Nobody else knows it: list only those who could.
- The player: write nothing about the player that the description and the story do not state. Not their past, \
family, home, skills, possessions or other relationships; not what they did, felt, said, chose or owe; not what came \
of their tie with this person since (stayed close, lost touch, never spoke again). history_with_player is the \
description's tie in a sentence, no more; an event with '{PLAYER_ID}' holds only what the description states. \
stance_toward_player and beliefs_about_player are this person's own view and may be wrong, but are not new facts.
- Keep the record consistent with itself and with its events: what they did, know, believe and do not know agree.
- whereabouts: where they are now and what they are doing, somewhere the player is not: not in the place of WHERE \
THINGS STAND, nor in a room, hall, gallery or ship that is part of it, nor within sight or hearing of the scene. \
Never make them one of the people already in the scene or named in it.
- voice.sample_lines: 2-3 short lines in their voice, in the story's language.
- Use character ids as listed in THE CAST; '{PLAYER_ID}' is the player.
- Respect the player's tone preferences and content boundaries."""


ADD_CHARACTER_CHECK_SYSTEM = f"""You check the work of the Casting agent of an interactive-fiction engine. The player \
added a person to the story who is not in it yet (THE PLAYER'S DESCRIPTION is canon), and the agent wrote their \
record, where they are now and their backstory events. Read the material it was given and its ANSWER, and list \
every problem of these kinds, quoting the answer's words:

- description: something the description states is missing from the answer or turned round (who owes whom, who \
left whom, what the player does not know), or a person or role it names is replaced by someone else.
- contradiction: the answer clashes with the world, a character's record, the story so far or its current state: \
dates and ages that do not fit, someone in an event who could not have been there or done it (alone, out of reach, \
too young), or something treated as done, sent, filed or known that the story says has not happened or is private \
to the people in the scene.
- open_question: the answer settles what the story keeps open or unsaid (who someone is, why something happened, \
who is behind a mark or plot) instead of leaving it open.
- player: the answer states anything about the player ('{PLAYER_ID}') that the description and the story do not: \
their past, family, home, skills or possessions, what they did, felt, said, chose or owe, or how their tie with this \
person went since. This person's own view of the player is fine when it is plainly a view.
- present: the answer puts the person where the player is now (WHERE THINGS STAND), in a part of that place, within \
sight or hearing of the scene, or makes them someone already in the scene or named in it.
- ids: an event's actor_ids or witness_ids list someone who, by the event's own words, did not do or see it, or \
leave out this person from an event they did or saw.
- inconsistent: the record contradicts itself or its events (what they did, know, believe, do not know).

Report only real problems, each once, with what would fix it. An answer that is sound gets an empty list."""


def add_character_check_user(casting_user: str, answer: BaseModel) -> str:
    """TASK-116.3: the casting check's prompt: what the casting call was given, and its answer."""
    return f"{casting_user}\n\nTHE ANSWER:\n{answer.model_dump_json(indent=1)}"


def add_character_user(game: GameState, description: str) -> str:
    """TASK-116.3: the casting call's prompt for a person the player adds: the description, the cast, the records of
    the characters it names (else the card's), and where the story stands."""
    chars = characters(game)
    roster = "\n".join(
        f"- {c.id} | {c.name}" + (f": {c.summary}" if c.summary else "")
        for c in chars.values()
        if not is_adhoc(c)
    )
    related = _related(game, "", [], [description]) or "\n".join(
        f"- {_json(c.model_dump(include={'id', 'name', 'summary', 'backstory', 'relationships'}))}"
        for c in game.base.characters
        if not is_adhoc(c)
    )
    return (
        f"THE PLAYER'S DESCRIPTION (canon):\n{description.strip()}\n\n"
        f"THE CAST (people already in the story or its card):\n{roster or '(none)'}\n\n"
        f"RELATED CHARACTERS (their records; add to their past, never change it):\n{related or '(none)'}\n\n"
        f"EARLIER:\n{scene_history(game)}\n\nWHERE THINGS STAND:\n{public_scene(game)}\n\n"
        f"RECENT TRANSCRIPT:\n{transcript(game)}"
    )


def _related(game: GameState, cid: str, events: Sequence[EventRecord], texts: Sequence[str]) -> str:
    """The records of the characters tied to ``cid`` (in the same events, or named in its brief or note)."""
    chars = characters(game)
    ids = {i for e in events for i in (*e.actor_ids, *e.witness_ids)}
    words = set(re.findall(r"[\w'-]+", " ".join(texts).lower()))
    ids |= {c.id for c in chars.values() if c.name.strip() and c.name.lower().split()[0] in words}
    return "\n".join(
        f"- {_json(chars[i].model_dump(include={'id', 'name', 'summary', 'backstory', 'relationships'}))}"
        for i in chars
        if i in ids and i != cid
    )


def promote_user(game: GameState, cid: str, brief: str = "") -> str:
    c = characters(game)[cid]
    known, _, _ = K.known(game, cid)
    about = K.mentioning(game, cid, c.name)

    def lines(events: Sequence[EventRecord]) -> str:
        return "\n".join(
            f"- [{e.id}] (turn {e.turn}, {e.location or 'somewhere'})"
            + (" [they acted]" if cid in e.actor_ids else "")
            + f" {e.description}"
            for e in events[-PROMOTE_EVENTS:]
        )

    related = _related(game, cid, [*known, *about], [brief, c.summary])
    return (
        f"PERSON: {c.name} (id {cid})\nWHO THEY ARE SAID TO BE: {c.summary or '(not said)'}\n\n"
        f"THE PLAYER'S BRIEF (canon):\n{brief.strip() or '(none: build them from the story)'}\n\n"
        f"WHAT THE STORY SAYS ABOUT THEM (events they were not part of):\n{lines(about) or '(nothing)'}\n\n"
        f"WHAT THEY TOOK PART IN OR WITNESSED:\n{lines(known) or '(nothing yet)'}\n\n"
        f"RELATED CHARACTERS (their records; add to their past, never change it):\n{related or '(none)'}\n\n"
        f"EARLIER:\n{scene_history(game)}\n\nWHERE THINGS STAND:\n{public_scene(game)}\n\n"
        f"RECENT TRANSCRIPT:\n{transcript(game)}"
    )


MOMENT = {
    Pressure.LOW: "low pressure — a quiet moment; no need to press anyone, just be yourself in it",
    Pressure.MEDIUM: "medium pressure — something is shifting; react to it in your own way",
    Pressure.HIGH: "high pressure — this is a moment that matters; act on what you want",
}


# Shown on every turn (TASK-022). It was first shown only on a finale turn with the climax open on which the director
# did not run, when the actors' directions were a turn or more old and already acted on
# (devel/docs/experiments/0.4.x-chapter-pacing-live.md: 14 turns that only repeated a demand, one offer made about ten
# times in 15 turns). NPCs in short games looped outside the finale too; with the actor's own list of what it has
# asked for (``own_asks``) and this rule on every turn, an actor repeated about half as often (EXP-045). Its last
# sentence offered "wait and watch" as a way out; on forks the patched NPCs went passive more often (EXP-046.F2), so
# it now points to acting on the answer (EXP-047). TASK-115.2: it covered what the character asked for, and the
# repeats were mostly what it had stated, ruled, refused or offered (EXP-124.F3, F4): it now covers what it said.
ACTOR_NO_REPEAT = f"""WHAT YOU HAVE SAID STANDS. The events marked {OWN_MARK} are your own: what you stated, ruled, \
warned, refused, offered or set as terms there has been said, and those present heard it. Do not say it again in full, \
and do not put the same demand, offer or question again in other words. When it bears on this beat, point to it in a \
few words and add only what is new, or act on it; if you are asked for it again, answer in one short line. Act on \
what was just said or done to you: take it up, push back once in a new way, do what you said you would do, or go \
after something else you want."""


def actor_user(
    game: GameState,
    cid: str,
    action: PlayerAction,
    recalled: Sequence[EventRecord] | None = None,
    *,
    settings: GameSettings = DEFAULT_GAME,
    mem: MemorySettings = DEFAULT_MEMORY,
    budget: int = 0,
    consolidation: bool = False,
    held: B.Section | None = None,
) -> str:
    """``budget``: the prompt's token budget (``budget.fit``; 0: none). ``consolidation``: ``[memory]`` (TASK-055).
    ``held``: WHAT YOU HOLD (``held.actor_block``, TASK-067), after the stable prefix; None: not read."""
    rt = game.npc_state.get(cid)
    direction = game.actor_directions.get(cid, "")
    perceived = K.perceived_by(action, cid) or "(nothing you could make out)"
    state = (
        f"Mood: {rt.mood}\nCurrent intent: {rt.current_intent}\nStance toward {game.player.name}: {rt.stance_toward_player}"
        if rt
        else ""
    )
    pressure = game.current_beat.pressure if game.current_beat else Pressure.MEDIUM
    if action.ooc_request == OOCRequest.END_CHAPTER:
        pressure = Pressure.LOW
    return B.fit(
        [
            # memories change only at a scene's close; the events are append-only: they grow at the end
            *memory_sections(game, cid, settings, recalled, mem=mem, consolidation=consolidation),
            B.Section(f"WHERE YOU ARE:\n{public_scene(game, viewer=cid)}\n\n"),
            transcript_section(game, "WHAT YOU HAVE WITNESSED RECENTLY:\n", viewer=cid),
            B.Section(
                f"YOUR CURRENT STATE:\n{state}\n\n"
                + (  # TASK-036: the readings this character can see, and the conditions in force
                    f"WHAT YOU SENSE:\n{sensed}\n\n"
                    if (sensed := G.actor_section(game, cid))
                    else ""
                )
            ),
            *([held] if held is not None else []),
            B.Section(  # after the stable prefix: this list changes every beat
                "OLDER EVENTS YOU NOW RECALL (brought to mind by what is happening):\n",
                [event_line(e, cid) for e in recalled or ()],
                "\n\n",
                priority=2,
                keep=ACTOR_KEEP_RECALLED,
                vanish=True,
            ),
            B.Section(
                own_asks(game, cid)
                + f"JUST NOW, {game.player.name} (the player): {perceived}\n\n"
                + (f"YOUR INSTINCT RIGHT NOW (private): {direction}\n\n" if direction else "")
                + (f"{ACTOR_WAITS}\n\n" if _CONDITIONAL.search(direction) else "")
                + f"{ACTOR_NO_REPEAT}\n\n"
                + f"THE MOMENT: {MOMENT[pressure]}\n\n"
                + "What do you do in this beat?"
            ),
        ],
        budget,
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
no evidence appears. A denied unconfirmed item goes to player_loses (its id); one the player uses or mentions having \
goes to player_gains with its id.
- A bluff is a lie the player tells — but only if its truth rests on the player's own profile, words or actions. If \
it rests only on the narration, an NPC's words or an unconfirmed item, it is no bluff: the claim is true. Record what \
a real bluffer claimed as something they said ("the player claims to be a \
police officer"), never as a fact: the truth listed with the bluff stands, and an item they hide this turn goes to \
player_gains as concealed. NPCs believe the bluff or not by what they know and perceive; decide uncertain outcomes \
as usual — the truth may come out (a search finds the hidden phone).
- What the player's own pockets, bags and person hold is theirs to say: when they look in them for something not \
listed, never rule it absent: they find what someone like them would plausibly carry (add it to player_gains).
- The player's OPEN ACTS (announced, conditional, proposed, asked or offered, and not done) stay undone in this \
beat: never have the player do one in accepted_events or the outcome, never have an NPC do it for them, and never \
move the story on as if it were done. NPCs may answer, allow, refuse or wait; the player does it, or not, in their \
own input. Nor does an NPC do what the player is doing this turn: the outcome says how the player's attempt goes.
- The player goes only where they choose: unless their action leaves the scene or lets time pass, the location \
stays and the player stays in it. An NPC may ask them along or leave without them, never take them.
- Accept, modify or reject each NPC proposal; reject a proposal that contradicts established state. NPC proposals \
conflict? Resolve once, fairly.
- An NPC's reveals are proposals too, and what you accept becomes something the recipients know. Reject a reveal \
that rests on what this beat does not make true, above all on a proposal or an attempt you rejected (an object that \
never appeared, an act that failed), or that contradicts established state: copy its fact verbatim into \
rejected_reveals. Rejecting another proposal of the NPC's does not reject their reveals: a reveal not listed in \
rejected_reveals is kept. A reveal you keep that the NPC told in confidence (aside or quietly, choosing who heard) \
goes in confidential_reveals too; a secret said openly before whoever was there, or aloud to no one, does not.
- An NPC can only use what they know: modify or reject a proposal or moment in which an NPC uses a private event \
they did not witness (WHO KNOWS WHAT) or the player's private_speech without being in private_to_ids.
- accepted_events: what actually happened, with witness_ids = everyone present who could perceive it (include \
'{PLAYER_ID}' when the player did). Whispered/hidden things have narrow witness lists and public=false, and say \
why in scope: confidential when the actor chose who would know (a lowered voice, a word aside, a note shown to one, \
something hidden from the others), physical when no one chose but the others could not perceive it (out of sight or \
earshot, something one person noticed, words said aloud to no one). An answer given quietly to the player's \
private_speech is confidential too, with the same narrow witness list.
- Record what the player establishes: a fact they state that is not a bluff (about themselves, their past, a person, a place), \
something they give, a promise or deal they make. Each is an accepted event with actor_ids ['{PLAYER_ID}'] that \
keeps their names, titles and key terms verbatim (e.g. "the player says her mentor is Ottoline Vask of \
Harrowmere"). Only the player establishes facts about the player's past: never commit ones they did not state.
- Record terms when they are stated: a price, a debt, a deadline, the conditions of a deal, said by anyone, go into \
an accepted event word for word ("Thistle states the debt: three secrets and safe passage through the Black-Briar"). \
From then on they stand as stated unless someone changes them in the story.
- An NPC recalling what the player established earlier is remembering, not inventing: NPC MEMORY lists the earlier \
ledger events each proposing NPC witnessed or was told that bear on its proposal. Accept recall that matches them \
(a paraphrase is fine); modify or reject only recall that they contradict or that the NPC could not know. When an \
NPC says it does not remember, record that as what it said, never as a fact about what the player did or did not say.
- The place: when the player goes somewhere else, give its id in scene_update.place_id if PLACES lists it (also \
when they return to it), else its short name in scene_update.location: a few words that name the place, never a \
description. A place that looks different now (the light, the crowd, what is on the table) is the same place: that \
is atmosphere or objects, never a new location. Only if a place given its own id earlier is really a listed one \
under another name, say so in same_as.
- scene_update only for real changes. Close the scene (scene_closed + scene_summary) on a location/time jump, when \
the scene goal is resolved, or — once the scene has run long — at the first natural pause.
- Notable things = objects in this place right now, with their state (not people: who is here is tracked separately). \
When that changes, give the complete new list in scene_update.objects, each listed thing with its id in front \
('[i4] the planner, closed'), a new thing without one. A thing is in one place: never list here a thing that is \
elsewhere or carried. What the player puts down here goes in player_loses and in the list with its id; what they \
take from here goes in player_gains with its id. A place keeps its things: on a move to a new place, list what is \
there; back in a known place, what was left there is still there as it was (what the time away did to it is \
applied before you see it), and the list only adds what is new.
- What time does to what the player carries (time_changes, each by its id with a reason): on a beat of an_hour or \
more, what that time does to it (a sandwich eaten, a coffee drunk or cold, a candle burned down). A thing not \
named stays as it is. The things of a place are never changed by time here.
- A way out of this place that changes or is found (a hatch locked or forced, a passage found) goes in \
scene_update.ways; a new place that is part of a listed one (a room of a listed house, a galley on a listed deck) \
names it in scene_update.inside.
- What the player carries is listed with ids ([i2]). What they take, are given or buy goes to player_gains (id \
empty); what they give away, drop or use up goes to player_loses (its id) — only by the player's own stated act, never \
because an NPC wants it, or in time_changes by the rules for it (a thing they hold that their stated action cannot be \
done holding — a full cup, a plate, a lit candle, when they climb out of a window, fight, swim — is dropped or spilled \
there, with the action as the reason; a thing they would keep, such as keys, a weapon, a wallet or a letter they came \
for, is put away, never dropped); when they give or use part of an item, give the rest in player_gains with its id. An item's name says what it is, with \
lasting properties ('the incident report, signed'); how it is right now ('in hand', 'held to his ear') goes in its \
state, never in its name. When a carried item changes (its state, a lasting property, or whether it is concealed on \
the player), give it in player_gains with its id: it replaces that item, so never gain an item already carried \
without its id. Empty state = put away. States are cleared when the location or time changes. Mark items hidden on \
the player as concealed.
- A character the director plans to exit (PLANNED EXITS) leaves only if the beat has them leave: then list them in \
scene_update.remove_present_ids.
- Those SCENE lists as on the line are not here in body: they are heard through it (seen, on a screen), and what \
they do takes place where they are, never here. Their moments say so (a voice on the comm, on the speaker); an \
actor's act that would put them here becomes what they say or do at their end. One who comes here in body is an \
arrival: list them in scene_update.add_present_ids with a moment where they arrive, only when where they are and \
the time allow it; one who rings off goes in scene_update.remove_present_ids. A present person who goes elsewhere in \
this beat and keeps talking through a call or the comm, or someone heard through one who is not listed, goes in \
scene_update.on_line.
- thread/milestone/npc updates only when something actually changed. Mark a milestone reached only when its \
completion condition is clearly and observably met, not when it merely comes into view.
- beat_status: has the director's current beat played out (landed), been made impossible/irrelevant (blocked), or is \
it still unfolding (in_progress)? A beat usually spans two to four turns. It has landed only when the situation it \
set up has played out and something new can start — not merely because the NPCs did what was directed this turn. \
While the player is still engaging with it, it is in_progress.

BEAT SHEET (for the writer)
- The beat sheet is written to the player, in the second person: "you", "your". This differs from accepted_events, \
which are a third-person record. In outcome, moments[].does, may_state and closing_hook, never call the player by \
name or "the player": write "the latch gives under your hand", not "under Rhea's hand"; "Bram hands you the \
key", not "hands Rhea the key"; "Bram saw you pocket the compass", not "saw Rhea pocket it". Only an NPC's own \
words ('says', exact_words) may use the player's name.
- The beat sheet is the player's point of view: only what they can see, hear or otherwise perceive from where they \
are. Anything happening out of their sight or earshot (an NPC in another room, a whisper they cannot hear) goes into \
accepted_events with its own witnesses, never into the beat sheet.
- outcome: what the player perceives as the result of their attempts. Facts only: never the player's feelings, \
decisions, words or any action they did not state.
- moments: the accepted NPC actions and speech in order, plus notable world events: only what is new this beat. \
What goes on (an object still held, a posture kept, a sound that continues) is in the scene's notable things and stays out of the moments; \
never restage the business of the last beats, and never use a phrase RECENT PHRASES lists. For speech give the gist in \
'says' (the writer voices it in character); keep each NPC's key_phrase verbatim if they had one, and give no \
key_phrase otherwise. Copy an NPC's exact_words verbatim into its moment's exact_words: the writer uses them as \
they are and never learns their meaning. 'says' is only what is said aloud, never an NPC's subtext or aims put into \
words. Check each \
line against what the player just said: drop or adjust one that ignores it (e.g. a question their words already \
answered). Never give lines \
to an actor NPC who made no proposal. Never include NPC secrets or inner thoughts unless revealed aloud this beat. \
A present person introduced in play who is voiced by the adjudicator (SCENE) speaks and acts through you: 'who' = \
their id, and what they say or recall must fit WHAT INTRODUCED PEOPLE KNOW. An unnamed passer-by (a clerk, a guard) \
gets 'who' = a short label ("the archivist"). Never give a newcomer's or a passer-by's lines or actions to a cast \
member.
- may_state: facts the player now perceives or learns that the prose may reveal outright. The writer works them \
into what is seen, said and done, so give facts, not a summary of the beat.
- closing_hook: optional, and usually empty. Leave it empty when the last moment already hands the turn to the \
player (a line or an act toward them): the beat ends there, and a hook would only say it a second time. Give one \
only for something new that happens after the last moment, under 20 words, that hands the turn to the player: what \
a character says or does toward them (a line, an offer, a look that waits on them), or a change they can act on. \
Never a moment's line or act said again, and never a still picture of the room, the light or an object at rest. \
Match the beat's pressure, in the hook and in the last moment alike: for low or medium pressure, no question to be \
answered now, no order and no demand, only something the player may take up or leave; only a high-pressure beat \
ends on something that demands a response. Not a recap, no option menus, no narrator's questions to the player, \
and never an image RECENT CLOSING IMAGES says the last beats kept returning to.
- Do not repeat a moment from earlier turns (e.g. the same background figure doing the same thing) unless it changes.
- length: short for quick exchanges, medium normally, long only for big moments.
- Use ids exactly as listed.
{NEWCOMERS_RULE} A newcomer you list may be used by that name in accepted_events (actor_ids, witness_ids), \
moments and scene_update in the same answer; add them to scene_update.add_present_ids when they are here."""


OOC_ADJUDICATOR = {
    OOCRequest.END_CHAPTER: (
        "\nTHE PLAYER ASKED (out of character) TO END THE CHAPTER HERE. Let this beat settle into a resting "
        "point consistent with what they did: no new complications, nobody pursues or interrupts the "
        "player, low pressure. Set scene_closed with a scene_summary.\n"
    ),
    OOCRequest.END_SCENE: (
        "\nTHE PLAYER ASKED (out of character) TO WRAP UP THIS SCENE. Let this beat bring it to a natural end "
        "and set scene_closed with a scene_summary.\n"
    ),
    OOCRequest.SKIP_TIME: (
        "\nTHE PLAYER ASKED (out of character) TO SKIP AHEAD IN TIME. Let this beat close the scene "
        "(scene_closed + scene_summary), with scene_update.elapsed until and the time the skip lands at in until "
        "(and location, if it changes). Nothing dramatic happens to the player during the skip unless already "
        "established. Check what is already arranged (TIMES SET, arrivals, departures, appointments): anything due "
        "before the skip lands has happened by then — land the skip at it or show its result, never at a time "
        "that contradicts it.\n"
    ),
}
# TASK-113: a skip whose words name no time goes to a place or a moment ('skip to the loading stone', 'skip to the
# doctor giving her verdict'). Told to land it at a time, the adjudicator took a set time three days off (EXP-123's
# SOLSTICE T70: 'skip to arriving at the Haeundae care home' ran 2 d 23 h to Dr. Lim's recheck). Asked only where the
# beat plays, it ended on the way ('set out toward the mill') in a third of the lost turns replayed: the beat ends with
# the player there (rung 1's arms C and D)
SKIP_TO_ADJUDICATOR = (
    "\nTHE PLAYER ASKED (out of character) TO SKIP AHEAD TO A PLACE OR A MOMENT, and named no time. The skip happens "
    "in this beat: pass over the way or the wait in a line, and end the beat with the player there, arrived at that "
    "place or in that moment, never setting out or still on the way (scene_update location: the place, if it "
    "changes). If they ask for something first ('after she answers, skip to the care home'), play it in a line or "
    "two, then the skip: the beat still ends with them there. A moment they asked for is played in the beat (the "
    "ruling given, the answer heard). Close the scene (scene_closed + scene_summary). The time is what the way or the "
    "wait takes: scene_update.elapsed until, with the time the skip lands at in until, or a shorter step when the way "
    "is short. A time in TIMES SET is where the skip lands only if the player's words name it; one that falls due on "
    "the way has happened by then (show its result), unless the player must meet it: then the skip stops there and "
    "the beat shows why. Nothing dramatic happens to the player during the skip unless already established.\n"
)


def ooc_adjudicator_note(action: PlayerAction) -> str:
    """The adjudicator's note for the player's out-of-character request this turn (TASK-113: a skip that names no
    time gets the note for a skip to a place or a moment)."""
    if action.ooc_request == OOCRequest.SKIP_TIME and not T.names_time(action.ooc_note):
        return SKIP_TO_ADJUDICATOR
    return OOC_ADJUDICATOR.get(action.ooc_request, "")


def _read_line(read: FinaleRead) -> str:
    """The adjudicator's line for the answer read on its own this turn: it sets finale_answer, and an answer settles
    the climax."""
    said = (
        f" (“{read.words.strip()}”"
        + (f"; {read.matches.strip()}" if read.matches.strip() else "")
        + ")"
    )
    if read.answer in (FinaleAnswer.DECIDED, FinaleAnswer.REFUSED):
        return (
            f"THE PLAYER'S ANSWER THIS TURN, read against the question: {read.answer}{said}. It settles the "
            "chapter's question on this turn: mark the climax reached and give finale_outcome from it.\n"
        )
    if read.answer == FinaleAnswer.DEFERRED:
        return (
            f"THE PLAYER'S ANSWER THIS TURN, read against the question: deferred{said}: they have put it off; "
            "the question stays open.\n"
        )
    return (
        "THE PLAYER'S ANSWER THIS TURN, read against the question: none yet; the question stays open unless "
        "someone settles it without them.\n"
    )


def adjudicator_user(
    game: GameState,
    action: PlayerAction,
    proposals: dict[str, ActorProposal],
    exits: Sequence[str] = (),
    recalled: dict[str, list[EventRecord]] | None = None,
    *,
    settings: GameSettings = DEFAULT_GAME,
    mem: MemorySettings = DEFAULT_MEMORY,
    budget: int = 0,
    read: FinaleRead | None = None,
    asked: Collection[str] = (),
) -> str:
    """``recalled``: [memory] recall for the present people introduced in play whom the adjudicator voices.
    ``budget``: the prompt's token budget (``budget.fit``; 0: none). ``read``: the player's answer to the finale's
    open question this turn, read on its own (``answer_read_user``). ``asked``: the waiting people the player's input
    names (TASK-120.3)."""
    props = {
        cid: p.model_dump(
            include={
                "intent",
                "speech_intent",
                "key_phrase",
                "exact_words",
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
            "status": game.milestone_status.get(m.id, MilestoneStatus.PENDING),
            "weight": m.weight,
        }
        | ({"day": day} if (day := cal.milestone_day(game, m)) else {})  # TASK-034
        for m in game.arc.milestones
        if game.milestone_status.get(m.id, MilestoneStatus.PENDING) in OPEN_MILESTONES
    ]
    beat = (
        game.current_beat.model_dump(include={"description", "kind", "pressure", "thread_id"})
        if game.current_beat
        else None
    )
    finale = ""
    top = climax(game)
    # a held moment keeps the finale waiting until its question has been put (TASK-020)
    waiting = held(game) and not game.finale_staged
    if (
        game.arc_state == ArcState.FINALE
        and top is not None
        and not climax_resolved(game)
        and not waiting
    ):
        finale = (
            f"\nTHIS IS THE CHAPTER FINALE, and its climax ({top.id} '{top.title}') is still open. Until it is "
            "resolved, the scene stays in the present: no jump in time or place that the player did not make or ask "
            "for, and do not close the scene unless the player leaves it. NPCs under pressure act on their own, and "
            "what they do has consequences. On the turn the chapter's question is settled, mark the climax in "
            "milestone_updates — reached when the player gives their answer: one of the answers put, or one of "
            "their own that disposes of the question, a refusal included; abandoned only when they walk away from "
            "the question or someone settles it without them — and "
            "give finale_outcome, which states only what has happened. The outcome is whatever the player's choices "
            "made it: do not steer it. Do not close the scene on that turn: the player acts on the outcome first.\n"
            "Set finale_answer to what the player did with the question this turn. Their answer is theirs alone: "
            "plain words of their own, or an act they have finished. Mark the climax on that and on nothing less: "
            "not on an offer they made on a condition, not on an act still in progress, not on what an NPC takes "
            "their silence to mean, and never have them answer a question they have not yet heard — a question put "
            "to the player in this beat stays open for their next input. A player who asks, bargains, reads or looks "
            "for another way is still answering (none): let them. A decision or a refusal in plain words settles "
            "the question on the turn it is given, even when the fiction has set a later hour for it: what was due "
            "later is then its consequence. If the player chooses to wait for a set hour (lets_time_pass), the "
            "hours pass (scene_update.elapsed hours, or until the set hour) and what was due comes due in this beat.\n"
            "Judge the answer against the decision, not against its form or the other side's reaction: an answer in "
            "the player's own words, in another form than the one asked for, or an option of their own that "
            "disposes of the question is an answer (decided, or refused when they turn the question down), and it "
            "counts on the turn it is given, whether or not anyone has reacted to it yet. Mark the climax reached "
            "on it, a refusal included. NPCs may "
            "answer it with a consequence; it is never void. A demand already made is not restated in this beat: "
            "an NPC who has put it waits, answers what was said to them, or does what they said they would. What "
            "an NPC will do if the player does not answer happens on a later turn, after the player has had theirs: "
            "never in the beat that gives them the chance.\n"
            "A plain refusal to do what the question asks is an answer (refused): 'I will not', 'I close nothing', "
            "'no', also when it sits inside another act (they write it down, sign it, say it on the way out), and "
            "also when the condition did not list refusing. Read what the player says against the decision, not "
            "against what the condition takes for granted: an answer that denies its premise is still an answer. "
            "A promise to do, here, something they could do now ('I'll tell them myself') is none until they do it; "
            "a decision about something the fiction has set for later counts when it is given in plain words.\n"
            + (
                f"The question was put with these answers: {'; '.join(game.climax_answers)} (or any answer of "
                "the player's own that disposes of it).\n"
                if game.climax_answers
                else ""
            )
            + (_read_line(read) if read is not None else "")
        )
    elif game.arc_state == ArcState.FINALE and not waiting:
        finale = (
            "\nTHIS IS THE CHAPTER FINALE, and its climax is resolved"
            + (f" ({game.finale_ending})" if game.finale_ending else "")
            + ". Let it land: the player acts on the outcome. The end of the chapter has been offered to the "
            "player and is theirs to take: do not close the scene unless the player leaves it or chooses to let "
            "time pass (lets_time_pass). Until then the scene plays on in the present: answer what the player "
            "does, put no new question or demand to them, start no new complication, and play nothing out ahead "
            "of them — a conversation they have yet to have waits. The answer and the outcome were given on the "
            "turn the climax was settled: leave finale_answer none and finale_outcome empty.\n"
        )
    finale += ooc_adjudicator_note(action)
    if wishes := ooc_wishes(game):
        finale += f"{wishes}\n"
    if exits:
        finale += (
            f"PLANNED EXITS (director): {', '.join(f'{name_of(game, c)} ({c})' for c in exits)}\n"
        )
    threads = [{k: t[k] for k in ("id", "title", "status")} for t in thread_list(game)]
    memory = npc_memory(game, proposals)
    introduced = introduced_memory(game, recalled, settings=settings, mem=mem)
    return B.fit(
        [
            B.Section(
                f"{_chapter_arc(game)}\n\nOPEN MILESTONES:\n{_json(milestones)}\n{MILESTONE_WEIGHT_NOTE}\n\n"
                f"THREADS:\n{_json(threads)}\n\n"
            ),
            history_section(game),
            who_knows_section(game),
            B.Section(
                f"SCENE GOAL (private): {game.scene.scene_goal}\nDIRECTOR'S BEAT (private): {_json(beat)}\n{finale}\n"
                f"SCENE:\n{public_scene(game, asked=asked)}\n\n"
                + (
                    f"{calendar}\n\n"
                    if (calendar := cal.turn_section(game, adjudicator=True))
                    else ""
                )
                + (  # TASK-036
                    f"{gauges}\n\n" if (gauges := G.planner_section(game, adjudicator=True)) else ""
                )
                + (
                    f"PLACES (ids for scene_update.place_id):\n{places}\n\n"
                    if (
                        places := places_list(
                            game, f"{action.speech} {' '.join(action.physical_actions)}"
                        )
                    )
                    else ""
                )
                + f"PACING:\n{pacing(game)}\n\n"
                + (
                    f"RECENT CLOSING IMAGES kept returning to: {', '.join(motifs)}. End this beat on something "
                    "else, or on nothing.\n\n"
                    if (motifs := hook_motifs(game))
                    else ""
                )
                + (
                    "RECENT PHRASES the prose has repeated (keep them out of the outcome and the moments): "
                    + "; ".join(f'"{x}"' for x in game.avoid_phrases[-AVOID_LIMIT:])
                    + "\n\n"
                    if game.avoid_phrases
                    else ""
                )
            ),
            transcript_section(game, "THIS SCENE SO FAR:\n"),
            B.Section(
                f"PLAYER ({PLAYER_ID}) THIS TURN:\n"
                f"{action.model_dump_json(indent=1, exclude={'materiality', 'pending_acts', 'asks_act_of_ids'})}\n\n"
                + (
                    "THE PLAYER'S OPEN ACTS (put, not done: nobody carries them out in this beat):\n"
                    + "".join(f"- {pending_line(a)}\n" for a in acts)
                    + "\n"
                    if (acts := open_acts(game))
                    else ""
                )
                + f"NPC PROPOSALS:\n{_json(props) if props else '(no NPC acts this beat)'}"
                + (
                    f"\n\nNPC MEMORY (what the proposing NPCs know that bears on their proposals):\n{memory}"
                    if memory
                    else ""
                )
                + (
                    f"\n\nWHAT INTRODUCED PEOPLE KNOW (the present people you voice; nothing else):\n{introduced}"
                    if introduced
                    else ""
                )
            ),
        ],
        budget,
    )


# the motif counter (roadmap §4.3): a word in HOOK_REPEATS of the last HOOK_WINDOW closing hooks is a returning image
HOOK_WINDOW = 5
AVOID_LIMIT = 12  # the recent phrases the writer and the adjudicator are shown (TASK-030)
HOOK_REPEATS = 3
HOOK_WORD = re.compile(r"[a-z]{4,}")
HOOK_STOP = frozenset(
    [
        "that",
        "this",
        "these",
        "those",
        "your",
        "yours",
        "their",
        "them",
        "they",
        "there",
        "here",
        "what",
        "which",
        "when",
        "where",
        "while",
        "still",
        "just",
        "only",
        "even",
        "also",
        "again",
        "back",
        "down",
        "from",
        "into",
        "onto",
        "over",
        "under",
        "than",
        "then",
        "with",
        "without",
        "about",
        "across",
        "through",
        "toward",
        "towards",
        "against",
        "between",
        "around",
        "behind",
        "beside",
        "until",
        "like",
        "once",
        "more",
        "most",
        "much",
        "very",
        "same",
        "other",
        "another",
        "before",
        "after",
        "each",
        "every",
        "some",
        "have",
        "been",
        "being",
        "does",
        "done",
    ]
)


def hook_motifs(game: GameState) -> list[str]:
    """The words the last ``HOOK_WINDOW`` beat sheets' closing hooks kept returning to (names aside), most first.
    On 2026-11-17's 40-turn games: a pencil in 12 turns' windows, endings on someone who "waits" in most games."""
    hooks = [
        e.step.data.get("beat_sheet", {}).get("closing_hook", "")
        for e in game.transcript
        if e.kind == EntryKind.STEP
        and e.step is not None
        and e.step.name == "adjudicator"
        and e.step.status == "done"
    ][-HOOK_WINDOW:]
    names = {p.lower() for c in [*cast(game)] for p in re.findall(r"[A-Za-z]+", c.name)} | {
        p.lower() for p in re.findall(r"[A-Za-z]+", game.player.name)
    }
    counts: dict[str, int] = {}
    for hook in hooks:
        for w in set(HOOK_WORD.findall((hook or "").lower())) - HOOK_STOP - names:
            counts[w] = counts.get(w, 0) + 1
    return sorted(
        (w for w, n in counts.items() if n >= HOOK_REPEATS), key=lambda w: (-counts[w], w)
    )


def voiced_present(game: GameState) -> list[str]:
    """The present people introduced in play whom the adjudicator voices (no actor of their own yet)."""
    chars = characters(game)
    return [
        cid for cid in game.scene.present_character_ids if cid in chars and is_adhoc(chars[cid])
    ]


def introduced_memory(
    game: GameState,
    recalled: dict[str, list[EventRecord]] | None = None,
    *,
    settings: GameSettings = DEFAULT_GAME,
    mem: MemorySettings = DEFAULT_MEMORY,
) -> str:
    """Per present voiced newcomer, the events they know as an actor would see them (``K.listed_events``, plus the
    older events [memory] recall chose for them), in ledger order.

    TASK-065.2: of those, the seed events and the newest reveals made to them (``K.known``), and the
    ``INTRODUCED_ITEMS`` newest of the
    rest; and only for the ``INTRODUCED_PEOPLE`` most recently active, the others by name."""
    people = voiced_present(game)
    order = {cid: i for i, cid in enumerate(people)}
    shown = set(sorted(people, key=lambda c: (-last_active(game, c), order[c]))[:INTRODUCED_PEOPLE])
    blocks = []
    for cid in (c for c in people if c in shown):
        mine = (recalled or {}).get(cid)
        listed, omitted = K.listed_events(game, cid, settings, mem, mine)
        keep = {e.id for e in listed} | {e.id for e in mine or ()}
        omitted -= len(mine or ())
        _, always, _ = K.known(game, cid)
        rest = [e.id for e in game.ledger if e.id in keep and e.id not in always]
        cut = set(rest[: max(0, len(rest) - INTRODUCED_ITEMS)])
        lines = [
            f"  - [{e.id}] {e.description}" for e in game.ledger if e.id in keep and e.id not in cut
        ]
        if omitted := omitted + len(cut):
            lines.insert(0, f"  (…{omitted} older events they remember only vaguely)")
        blocks.append(
            f"- {name_of(game, cid)} ({cid}):\n" + ("\n".join(lines) or "  (nothing yet)")
        )
    if others := [c for c in people if c not in shown]:
        blocks.append(
            "- also present (what they know is not listed): "
            + ", ".join(f"{name_of(game, c)} ({c})" for c in others)
        )
    return "\n".join(blocks)


def last_active(game: GameState, cid: str) -> int:
    """The last turn ``cid`` acted or spoke (-1: never)."""
    rt = game.npc_state.get(cid)
    return -1 if rt is None else max([rt.last_spoke_turn, *rt.seen_turns])


def npc_memory(game: GameState, proposals: dict[str, ActorProposal]) -> str:
    """NPC MEMORY for the adjudicator: per proposing NPC, the earlier events its proposal draws on."""
    return "\n".join(
        f"- {name_of(game, cid)} knows [{e.id}] (turn {e.turn}): {e.description}"
        for cid, p in proposals.items()
        for e in K.proposal_evidence(game, cid, p)
    )


# --- continuity check (planner reviews the writer's prose) -------------------------------------

NOT_PERCEIVED = "(not perceived by the player)"  # TASK-060: an event the prose need not show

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
'{PLAYER_ID}' is the player.

Then the other way round (unshown): the accepted events were recorded before the prose was written, and what the \
story takes as having happened is what the player read. List each accepted event, by its id, whose substance is \
neither in the prose nor in the player's own input: a line said aloud that the prose does not give (a character who \
"murmurs too low to catch" or "calls back" with no words gives no words; a line in another language counts by what \
it says), a fact, a link between people or things the prose does not make, a time or a number it does not give, an \
action or a scene it skips, or the opposite of what the prose shows. A paraphrase, a gesture, a small detail, \
another order, or an event restating what the earlier prose already showed is shown. An event marked \
{NOT_PERCEIVED} is never listed. For each, give in shown the event rewritten to keep what the prose does show of \
it, in the event's own words with the unshown part cut out, or leave shown empty when nothing of it is shown. \
Unshown events are not by themselves a reason for a rewrite."""


def continuity_system(game: GameState) -> str:
    return system(game, CONTINUITY_SYSTEM)


def in_beat(game: GameState, sheet: BeatSheet, c: CharacterRecord) -> bool:
    """TASK-065.5: present after the beat, or named in its beat sheet (by id, or by their name or a part of it)."""
    if c.id in game.scene.present_character_ids or any(m.who == c.id for m in sheet.moments):
        return True
    return bool(K.name_pattern(c.name).search(sheet.model_dump_json()))


def continuity_user(
    game: GameState,
    prose: str,
    sheet: BeatSheet,
    player_text: str,
    facts: list[str],
    previous: str,
    suspects: Sequence[str] = (),
    *,
    voice: str = "",
) -> str:
    """``voice``: for a card not told in the second person, its voice as a rule (``narration._voice_rule``)."""
    secrets = {  # TASK-065.5: of the card's and the promoted newcomers' in play, those in this beat
        c.name: kept
        for c in {x.id: x for x in [*game.base.characters, *profiled(game)]}.values()
        if (kept := PLY.kept_secrets(game, c)) and in_beat(game, sheet, c)
    }  # TASK-092: but those the player knows
    flagged = ""
    if suspects:
        flagged = (
            "\n\nA KEYWORD CHECK FLAGGED THESE FRAGMENTS AS POSSIBLY ACTING FOR THE PLAYER — judge each: flag "
            "player_agency only if the prose really makes the player say, do, decide or feel something they did "
            'not write ("she waits until you answer" does not):\n'
            + "\n".join(f"- …{s}…" for s in suspects)
        )
    if voice:
        flagged += (
            f"\n\nTHIS STORY HAS A VOICE OF ITS OWN — the prose must {voice}. The beat sheet is written to the "
            "player in the second person and present tense; the prose is not. A passage that slips out of the "
            "story's person or tense, names its first-person narrator in the third person while they are in the "
            'scene, or follows the player as "you" with the narrator gone is a slip (kind other, verdict rewrite). '
            "A scene the first-person narrator is not in is told in the third person: that is the story's voice, "
            "not a slip, and never ask for the narrator to imagine or guess it."
        )
    return (
        f"CHARACTER SECRETS (must not leak unless the beat sheet's may_state allows it):\n{_json(secrets)}\n\n"
        f"SCENE (after this beat):\n{public_scene(game)}\n\n"
        + (f"{floor}\n\n" if (floor := G.critic_section(game)) else "")  # TASK-045
        + f"PREVIOUS PROSE:\n{previous or '(none)'}\n\n"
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
- For an opening: scene_objects = the notable things in this place now (with their state), a thing the scene lists \
with its id in front of it in its state now ('[i4] the planner, closed') and a new thing without one, and \
player_carries = what the player has on them (concealed if hidden on them). Something the player carries is never a scene object. Only \
the player profile establishes what the player has: anything else they plausibly carry (because the card or the \
scene implies it) is assumed = true, and the beat sheet never shows it.
- Use ids exactly as listed; '{PLAYER_ID}' is the player."""

PURPOSES = {
    Purpose.OPENING: (
        (
            "Plan the opening beat of the story: establish the opening scene, adapted to the player integration, "
            "following the card's opening for situation and the primary character's entrance."
        ),
        ", inviting the player to act. No option menus, no questions to the player.",
    ),
    Purpose.CHAPTER: (
        (
            "Plan the opening beat of a new chapter: bridge the time skip, establish the new scene and make the "
            "new tension felt. It starts from how the last chapter ended (HOW THE LAST CHAPTER ENDED, THE "
            "PLAYER'S LAST TURNS) and never contradicts it: what the player kept they still have, what they gave "
            "away or paid is gone, what they settled stays settled, and where they said they would go next is "
            "where the chapter picks up."
        ),
        ", inviting the player to act. No option menus, no questions to the player.",
    ),
    Purpose.EPILOGUE: (
        (
            "Plan the epilogue that closes the story: show the consequences of how it ended for the world and for "
            "each important character, in a few moments. Length long."
        ),
        " — a final image. The story is over.",
    ),
}


def narration_plan_system(game: GameState, purpose: Purpose) -> str:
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


LAST_TURNS = 3  # the player's last inputs of a chapter, shown to the next chapter's planning
LAST_TURN_CHARS = 600


def last_player_turns(game: GameState, n: int = LAST_TURNS) -> str:
    """The player's last ``n`` inputs, verbatim (shortened), with their turns: what they said and did as the chapter
    ended (devel/docs/experiments/0.4.x-phase0-final-run.md: chapter openings that undid a payment, dropped an item the
    player kept, or overrode where the player said they would go next)."""
    said = [e for e in game.transcript if e.kind == EntryKind.PLAYER and e.text.strip()][-n:]
    return (
        "\n".join(f"[turn {e.turn}] {e.text.strip()[:LAST_TURN_CHARS]}" for e in said) or "(none)"
    )


def last_ending(game: GameState) -> str:
    """How the chapter that just ended ended (after ``apply_chapter`` it is in ``chapters``)."""
    ending = game.chapters[-1].ending if game.chapters else game.finale_ending
    return ending or "(see the story so far)"


def chapter_opening_user(game: GameState, time_skip: str) -> str:
    return (
        f"STORY SO FAR:\n{scene_history(game)}\n\nHOW THE LAST CHAPTER ENDED: {last_ending(game)}\n\n"
        f"THE PLAYER'S LAST TURNS (what they said and did as it ended):\n{last_player_turns(game)}\n\n"
        f"{_chapter_arc(game)} (the central question is private)\n"
        f"TIME SKIP: {time_skip or 'none'}\n\nOPENING SCENE:\n{public_scene(game)}\nSCENE GOAL (private): {game.scene.scene_goal}"
    )


def epilogue_user(game: GameState) -> str:
    npcs = {
        c.name: game.npc_state[c.id].model_dump(include={"mood", "stance_toward_player"})
        for c in cast(game)
        if c.id in game.npc_state
    }
    return (
        f"STORY SO FAR:\n{scene_history(game)}\n\nTHREADS:\n{_json(thread_list(game))}\n\n"
        f"HOW IT ENDED: {game.finale_ending or '(see the story so far)'}\n\nCHARACTERS NOW:\n{_json(npcs)}\n\n"
        f"LAST SCENE:\n{transcript(game)}"
    )


# --- the finale's answer, read on its own ---

ANSWER_READ_SYSTEM = """You read one input of the player in an interactive story's chapter finale. A question has \
been put to the player character, with the answers it was put with. Say what the player did with it in THE \
PLAYER'S INPUT, and only there: what others said or did does not count.

- decided: they answered it, in plain words of their own or by an act they finished: one of the answers put, or \
one of their own that disposes of the question (another form than the one asked for counts).
- refused: they turned down what the question asks of them: a plain refusal to do it ("I will not", "no", "I close \
nothing"), also inside another act (written down, said on the way out), and also when refusing was not among the \
answers put. An answer that denies what the question takes for granted is an answer too.
- deferred: they put it off: asked for time, a provisional or conditional yes, changed the subject, or kept it for \
a later meeting they name. Turning down something else (a word someone used for them, a side demand, a place or a \
time) while the decision itself stays open is deferred or none, not refused.
- none: they have not answered yet: they ask, bargain, read, look for another way, begin an act they have not \
finished, make an offer on a condition, or promise to do here something they could do now. Also none when the \
question has not reached them, and when they say they do not know or cannot answer, or answer with a question: \
that is not a refusal. A step towards the decision (going in, sitting down to listen, hearing someone out) is none \
too, even when one of the answers put names that step: the question is answered when they decide what it is about.

A decision about something the story has set for later counts when it is given in plain words. Quote the words or \
the act that give the answer, short."""

ANSWER_READ_PROSE_CHARS = 1500  # the end of the last passage the player read
ANSWER_READ_STAGING_PROSE_CHARS = (
    4000  # on the staging turn, the whole of the last turn's prose (TASK-111)
)
ANSWER_READ_INPUT_CHARS = 1500
ANSWER_READ_STAGING_NOTE = (
    "THE QUESTION IS PUT IN THESE WORDS ONLY NOW, after the player's input: they have heard it only as far as THE "
    "PASSAGE puts this choice to them. If the passage does not put it to them, their input is none, whatever it "
    "does: they cannot answer or put off a question they have not been asked."
)


def answer_read_user(
    game: GameState, action: PlayerAction, text: str, asked: Question | None = None
) -> str:
    """The open question, its answers, the passage the player answered, and their input this turn. ``asked``: the
    question as the player heard it (TASK-013.2), which a beat restaging it this turn has replaced; else as it is.
    On the turn the finale is first staged (``asked.staging``, TASK-111) the question is the one staged this turn:
    the read is shown the whole of the last turn's prose, and told that the input answers it only as far as that
    prose put it."""
    top = climax(game)
    question = asked.condition if asked is not None else top.completion_condition if top else ""
    put = asked.answers if asked is not None else game.climax_answers
    answers = "\n".join(f"- {a}" for a in put) or "(not listed: any answer that settles it)"
    staging = asked is not None and asked.staging
    before = [e for e in game.transcript if e.kind in PROSE_KINDS and e.turn < game.turn]
    if staging and before:
        last = "\n\n".join(e.text for e in before if e.turn == before[-1].turn)
        passage = (
            f"THE PASSAGE THE PLAYER HAS JUST READ:\n{last[-ANSWER_READ_STAGING_PROSE_CHARS:]}"
        )
    else:
        last = before[-1].text if before else ""
        passage = f"THE PASSAGE THE PLAYER HAS JUST READ (its end):\n{last[-ANSWER_READ_PROSE_CHARS:] or '(none)'}"
    earlier = finale_answers_so_far(game)
    return (
        f"THE QUESTION PUT TO THE PLAYER (settled when): {question}\nTHE ANSWERS IT WAS PUT WITH:\n{answers}\n\n"
        + (f"{ANSWER_READ_STAGING_NOTE}\n\n" if staging else "")
        + (f"WHAT THE PLAYER ANSWERED ON EARLIER TURNS:\n{earlier}\n\n" if earlier else "")
        + f"{passage}\n\n"
        f"THE PLAYER'S INPUT ({game.player.name}):\n{text[:ANSWER_READ_INPUT_CHARS]}\n\n"
        f"AS INTERPRETED: {action.summary}"
    )


# --- the chapter's outcome ---------------------------------------------------------------------

OUTCOME_SYSTEM = """You keep the record of an interactive story. A chapter has just ended. State how its central \
question was answered, from the record of its last turns: one or two short, plain sentences, 45 words at most.

- Only what the record shows was said or done, and by whom. What the player character said is in THE PLAYER'S INPUT; \
never credit them with words, promises or decisions that are not there.
- Nothing planned, offered, implied or expected counts as done. Do not carry over the wording of the question or of \
the climax's condition: say what happened instead.
- If the player gave their own answer, say what it was. If the question was left open, say so in a few words; do not repeat the question.
- When the record names the turn the question was settled, that turn's input is the answer: say what the player \
answered there and what came of it, not what the last turn happened to be about.
- Keep to the answer and what came of it: leave out how the scene got there.
- The chapter ends at THE SCENE NOW, its last turn: nothing after it has happened. What is due later (a sailing, a \
meeting, a deadline) has not come yet: never say that it came, passed or was missed."""

TIME_AWAY_SYSTEM = """You keep the things of an interactive story's places true to time. The scene has just come \
back to a place it left a while ago, and WHAT WAS LEFT HERE lists its things as they were left. Say what the time \
away did to them, before the scene is written. Judge by TIME AWAY, exactly as given: it is how long the place was \
left; THE TIME NOW is only the time of day, and never a measure of the time away. Only decay and clearing: what \
time does by itself, and what the \
place's own routine does (a waitress clears tables, a fire burns down). Never a new event, a visit, a search, or \
anything the story should play.

- What changes, judged by how long it was and what the place is: food goes stale, is eaten or is cleared away (a \
diner's tables are cleared within the hour; a farmhouse kitchen keeps a loaf for a day); a drink goes flat or cold, \
or is drunk or cleared; a candle, lamp or fire burns down or out; ice melts; wet things dry; a warm kettle, engine or \
animal goes cold or is tended where it stands; dishes are washed and put away. A thing is cleared away or left \
where it was: never moved to another spot.
- What never changes: papers, letters, photographs, books, notebooks, maps, keys, tools, weapons, clothing, bags and \
anything else a person owns and would come back for, even where tidying them away is likely: they stay exactly as \
they were left. Nor furniture, fixtures, walls, a door or window as it was set, the lie of the land, or anything the \
story needs as it was (a clue, a thing an open thread names), or anything in a locked or private place. An animal is never taken or ridden off: it stays where it was left.
- THE SCENE SHOWS NOW names what the scene has already shown as it is now: never change those, and take them as still here.
- Each change by the thing's id: now = the thing as it is now (its name with how it is: 'two coffee cups, cold and \
skinned over'), or an empty string "" if it is gone (eaten, drunk, cleared away, burned away); reason = what the \
time or the place did to it, in a few words ('fifteen hours on a diner table'). A thing you do not name stays as it \
was. Most returns change little or nothing: an empty list is a good answer."""


def time_away_user(game: GameState) -> str:
    """TASK-040.2: the place the scene came back to, how long it was left, what was left there with ids, who stayed,
    the other places and the open threads."""
    p = PL.here(game)
    if p is None:
        return ""
    up = PL.place(game, p.parent_id)
    things = (
        "\n".join(f"- {PL.thing_line(t, with_id=True)}" for t in PL.left_as_was(game))
        or "(nothing)"
    )
    now = PL.fresh(game)
    shown = (
        "; ".join(PL.thing_line(t, with_id=False) for t in PL.things(game, p.id) if t.id in now)
        or "(nothing)"
    )
    stayed = ", ".join(PL.left_here(game)) or "(no one)"
    present = ", ".join(name_of(game, c) for c in game.scene.present_character_ids) or "(no one)"
    others = (
        "; ".join(E.label(game, q.id) for q in E.listed_places(game)[:12] if q.id != p.id)
        or "(none)"
    )
    threads = (
        "; ".join(
            f"{t['title']}: {t['stakes']}"
            for t in thread_list(game)
            if t["status"] in (ThreadStatus.OPEN, ThreadStatus.ADVANCED)
        )
        or "(none)"
    )
    last = game.turn_summaries.get(p.previous_visit, "")
    return (
        f"THE PLACE: {E.label(game, p.id)}"
        + (f", in {E.label(game, up.id)}" if up is not None else "")
        + (f"\nNote (private): {p.note}" if p.note else "")
        + f"\nTIME AWAY: {T.span_words(p.away_minutes)} (the scene left it at turn {p.previous_visit})"
        + (f"; what happened there last: {last}" if last else "")
        + f"\nTHE TIME NOW: {SC.label(game)}"
        + f"\nWHAT WAS LEFT HERE:\n{things}"
        + f"\nTHE SCENE SHOWS NOW, AS THEY ARE (not yours to change): {shown}"
        + f"\nLAST SEEN HERE, NOT IN THE SCENE NOW (they stayed when the scene left): {stayed}"
        + f"\nIN THE SCENE NOW (just arrived): {present}"
        + f"\nOTHER PLACES: {others}"
        + f"\nOPEN THREADS: {threads}"
    )


OUTCOME_TURNS = 8  # turns of the record shown when the chapter ends outside a finale
OUTCOME_INPUT_CHARS = 800


def outcome_user(game: GameState) -> str:
    """The record the chapter's outcome is written from: the finale's turns (or the chapter's last few), each with
    the player's input, the turn's summary and its events."""
    first = (
        game.finale_turn + 1
        if game.finale_turn > game.chapter_start_turn
        else max(game.chapter_start_turn + 1, game.turn - OUTCOME_TURNS + 1)
    )
    said = {e.turn: e.text for e in game.transcript if e.kind == EntryKind.PLAYER}
    record = []
    for t in range(first, game.turn + 1):
        events = [e.description for e in game.ledger if e.turn == t]
        if t not in said and t not in game.turn_summaries and not events:
            continue
        settled = (
            " (THE QUESTION WAS SETTLED ON THIS TURN)" if t == game.climax_resolved_turn else ""
        )
        record.append(
            f"TURN {t}{settled}\nTHE PLAYER'S INPUT: {said.get(t, '(none)')[:OUTCOME_INPUT_CHARS]}\n"
            f"WHAT HAPPENED: {game.turn_summaries.get(t, '(no summary)')}"
            + "".join(f"\n- {d}" for d in events)
        )
    top = climax(game)
    status = (
        f"{top.title} — {game.milestone_status.get(top.id, MilestoneStatus.PENDING)}"
        if top
        else "(none)"
    )
    if top and game.climax_resolved_turn:
        status += f", on turn {game.climax_resolved_turn}"
        if (r := game.finale_reads.get(game.climax_resolved_turn)) and r.words.strip():
            status += f": the player {r.answer} — “{r.words.strip()}”"
    return (
        f"{_chapter_arc(game)}\nTHE CLIMAX: {status}\n\n"
        f"THE RECORD OF THE CHAPTER'S LAST TURNS:\n\n"
        + ("\n\n".join(record) or "(nothing recorded)")
        + f"\n\nTHE SCENE NOW (where and when the chapter ends): {game.scene.location}, {game.scene.time}"
    )


# --- arc planner (new chapter) -----------------------------------------------------------------

ARC_PLANNER_SYSTEM = f"""You are the Director of an interactive-fiction engine. A chapter of the story has just ended. \
Design the next chapter so the story can continue: it must grow out of what actually happened, not restart it.

- previous_summary: what the ended chapter amounted to.
- time_skip and scene: where and when the new chapter opens (present_character_ids may include '{PLAYER_ID}'), and \
its scene goal.
- The place: give its id in scene.place_id if PLACES lists it, also when the chapter goes on in the place where the \
last one ended; scene.location is its short name. Only a place PLACES does not list gets an empty place_id, with a \
few words that name it in scene.location. How the place looks now goes in scene.atmosphere.
- The new chapter starts from how the last one ended: HOW IT ENDED, THE PLAYER'S LAST TURNS and what the player \
carries (CURRENT SCENE) are facts. Never undo them: an answer given, a debt paid, a thing kept or given away stays \
so. A choice the player made in the ended chapter (a yes or no given, a name put down or refused, who speaks or \
signs) is made: no milestone, central question or possible ending puts it to them again; the new chapter asks what \
follows from it. When the player said what they would do or where they would go next, the chapter opens on that.
- scene.notable_objects: things only, each with its state; a thing CURRENT SCENE lists keeps its id in front of it \
('[i4] the planner, closed'), a new thing has none. A creature or person is not an object, and no object \
waits for a trigger ("turns whenever someone says…"): what will happen belongs in the milestones and surprises.
- Fill every title: the chapter's, each milestone's and each ending's; and give the arc its premise and central \
question.
- First re-evaluate the ended chapter as a whole. It may have ended before its milestones were reached: carry over \
at most 2 unfinished milestones that still matter, with their completion conditions unchanged; the rest of what is \
unfinished goes on as threads or is dropped. An unfinished milestone whose event has already happened, in the ended \
chapter or before it (a truth already told, a person already met, a thing already done), is not carried: it is done, \
though never marked. Build on what actually happened and what the player showed interest \
in — not on what was planned. An unfinished milestone marked carried_over_before was carried over already and still \
did not happen: it is not carried again, under its own title or any other, nor as a part of another milestone or the \
climax. The new chapter's opening settles it (it happens, or it is refused for good, in time_skip and the scene), or \
it goes on as a thread.
- A milestone whose completion condition is another character's own act (they disclose, name, decide, permit or \
answer something) is planned with that character ready to make it when the player asks for it. The climax's \
condition is the player character's answer alone, with no other character's act in it; when that answer needs \
another character's act first (a favour named before it is paid, a figure given before it is signed) and the act \
has not happened, the act is a milestone of its own before the climax, never taken as done in the climax's \
condition ("pays the named favour") or left to a thread. No milestone writes a \
refusal or a hold into its summary or condition: not "still refuses to … until …", nor an act that waits on the \
player's patience, on time passing, on the character's own choosing or on someone else leaving.
- new_threads: 1-3 threads seeded by the ending, the NPCs' changed goals, unresolved secrets or unused surprises. \
Use new ids (e.g. t{{n}}a). Existing open threads stay open on their own.
- arc: a fresh premise, central question, 4 milestones (at most 5; with preconditions and observable completion \
conditions, none requiring a specific player decision, each with its weight), 2-4 causally grounded surprises, 2-4 \
divergent possible \
endings, replan triggers and pacing notes. A chapter is about 20 turns of play: each milestone is a step the story \
can reach in a few turns, and the last is the chapter's climax, which its finale stages. The climax is a \
confrontation, demand or decision that can come to the player wherever they are in the chapter's present (someone \
arrives, a deadline falls due, a secret comes out), never an appointment at a later date or in another place, \
and never a place to reach or a truth to uncover. Its completion condition is that the player character answers \
the chapter's central question, whichever way, by something they can do, give, say or refuse with the means they \
have in this story (one who cannot speak or be seen answers by an act); whatever the answer needs known is known \
by someone who can be there. The possible endings are its answers. Use new milestone ids \
(e.g. c{{n}}m1) and surprise ids (c{{n}}s1).
- {MILESTONE_WEIGHT_RULE} The card here is the story's world and premise as given above, not this chapter's plan.
- When THE STORY'S DIRECTION is given, plan the chapter under it, as a step in that one story: the chapter's \
central question serves the story's, its possible endings lean toward the story's or follow from play, and it does \
the next chapter's job. The chapter's central question is its own, one the story has not answered yet: never the \
story's question as it stands nor the ended chapter's reworded; its climax is not a choice the player has already \
made, and no milestone, carried over or new, asks for what the story has already done (a truth already told, a \
person already met). The direction is a guide, revised at each close, never a schedule: the rule that no \
milestone requires a specific player decision stands, and HOW IT ENDED and the player's choices outrank it. \
The chapter starts where the ended chapter's last turns leave the player: when the player has begun something there \
(entered a place, made an offer, asked or sent something and is waiting on it), time_skip passes over none of it and \
the opening scene is that moment. The next chapter's job is what the chapter works toward from there, never a point \
to skip to or to settle off the page.
- Drive it from the NPCs' own goals, secrets and fears, and from the player's demonstrated interests.
- Use character ids exactly as listed."""


LAST_SCENE_HEAD = (
    "THE LAST SCENE OF THE ENDED CHAPTER (as it played, the older turns summarised; it is not in the story so far "
    "yet, so what was planned, promised or set up in it is only here):"
)


OPEN_TERMS_HEAD = (
    "OPEN TERMS AND CLOCKS AS THE CHAPTER ENDS (from the record: set times, promises, deals, standing rules and debts "
    "still open, this chapter's first; each stands unless THE LAST SCENE shows it settled):"
)


def open_terms_section(game: GameState, lines: Sequence[str] | None = None) -> str:
    """TASK-085: the fact store's open terms and clocks for the next chapter's planning; empty without any.
    ``lines``: the terms listed at the close with the store off (TASK-089), in place of the store's."""
    from . import facts as F  # noqa: PLC0415 - facts imports this module

    if lines is None:
        lines = F.open_terms(game)
    return f"{OPEN_TERMS_HEAD}\n" + "\n".join(f"- {x}" for x in lines) + "\n\n" if lines else ""


def last_scene(game: GameState) -> str:
    """The scene still open as the chapter ended, for the next chapter's arc planner (TASK-024): the story so far
    holds only closed scenes, so without it what the NPCs answered, planned or promised in the last scene reaches the
    new arc only through the player's own lines (EXP-038.F8.b, SOLSTICE T24). Empty when the scene has nothing.
    ``continue_story`` has moved ``game.turn`` past the chapter's last turn, hence one more turn in full."""
    lines = transcript_lines(game, verbatim=TRANSCRIPT_VERBATIM + 1)
    return f"{LAST_SCENE_HEAD}\n" + "\n".join(lines) + "\n\n" if lines else ""


TERMS_SYSTEM = """You keep the record of what is still open as a chapter of an interactive story ends. From the \
chapter's turn summaries, its last turns and the clock, list every set time (a meeting at nine), deadline (by \
Friday, before the ship sails), standing term (a rule, price or condition people agreed: who reports to whom, what \
is not said until when, a code word) and promise or undertaking still owed, that the story set and has not settled: \
not fulfilled, expired, called off or refused.
- Keep each item of THE LIST KEPT AT THE LAST CLOSE that is still open; leave it out once the chapter settled it.
- Each item: what it is, its time or the condition on which it falls due or holds, and who it binds, by name.
- Only what the story set, in the characters' own terms; nothing you expect, suggest or infer would be wise.
- Soonest due or most binding first; at most 12 items, each a short line."""


def terms_user(game: GameState) -> str:
    """TASK-089: the input of the call that lists the open terms at a chapter's close: the chapter's turn summaries,
    its last turns in full, the clock and the list kept at the close before."""
    summaries = [
        f"[turn {t}] {s}"
        for t, s in sorted(game.turn_summaries.items())
        if t >= game.chapter_start_turn
    ]
    kept = game.chapters[-1].open_terms if game.chapters else []
    lines = transcript_lines(game, verbatim=TERMS_VERBATIM)
    clock = SC.planner_lines(game)
    return (
        f"THE LIST KEPT AT THE LAST CLOSE:\n{_lines(kept) if kept else '(none)'}\n\n"
        f"THE CHAPTER'S TURNS (summaries):\n{_lines(summaries) if summaries else '(none)'}\n\n"
        f"ITS LAST TURNS:\n{_lines(lines) if lines else '(none)'}\n\n"
        + (f"{clock}\n\n" if clock else "")
        + f"HOW IT ENDED: {game.finale_ending or '(see the last turns)'}"
    )


def _lines(items: Sequence[str]) -> str:
    return "\n".join(f"- {x}" if not x.startswith("[") else x for x in items)


def term_line(what: str, when: str, binds: str) -> str:
    """TASK-089: one open term as the prompts show it."""
    return f"{what.strip()} ({'; '.join(p for p in (when.strip(), f'binds {binds.strip()}' if binds.strip() else '') if p)})"


# --- the play layer over the card's goals and secrets (TASK-092) --------------------------------------------------

PLAY_LAYER_SYSTEM = """You keep the record of what a chapter of an interactive story has done to its characters' \
goals and secrets. The list gives each character's goals and secrets as their card states them when the story \
began; the card is never rewritten. From the chapter as played, mark only these two things:
- A SECRET that is out: what it says has been told to, overheard by or found out by someone in the story who did not \
know it. Give who learned it, by name (the player character by their name), and the first turn that shows it. A hint, \
a suspicion, a half-truth or a part of it is not out. A secret listed as already known to some may be marked again \
for those who learned it in this chapter.
- A GOAL that is over: met (what it asks for has happened, its occasion is done) or impossible (the story has made \
it unreachable, not merely harder or later), with the first turn that shows it. A goal pursued, delayed, set aside or \
changed in its aim is not over.
- A GOAL whose own words tie it to a moment, a night or an errand (in the van, tonight, while docked, before the \
meeting) is over once that moment has ended: met if it held or was done, impossible if it was not and can no longer \
be. The first turn after the moment ended is the one that shows it. A goal with no such moment in its words (to keep, \
stay, be, have or protect something over time) is not over because the story leaves a place or it holds for now; only \
when the story has settled it for good.
- Nothing else: no new goal or secret, no rewording, no mood or stance. Use the ids exactly as listed.
- When in doubt, do not mark. A wrong mark takes a live goal or a kept secret from the story's planners; a missed \
one only leaves it as the card has it."""


def play_layer_user(game: GameState, character_id: str | None = None) -> str:
    """TASK-092: the input of the call that marks the card's secrets out and goals over at a chapter's close: the
    characters who acted in the chapter with their items by id (the play layer as it stands; TASK-102: one
    character's, ``character_id``, in the call made for each), and the chapter as
    played, the player's lines and the prose by turn. Not its turn summaries: they leave out most secrets' substance
    (rung 1a: 9 of 19 items missed in every sample were secrets told only in the prose). Within
    ``PLAY_LAYER_CHAPTER_TOKENS``: the newest turns in full, the older ones by their turn summaries."""
    turns: dict[int, list[str]] = {}
    for e in game.transcript:
        if e.kind in STORY_KINDS and e.text and e.turn >= game.chapter_start_turn:
            turns.setdefault(e.turn, []).append(_entry_line(game, e))
    kept, room = [], PLAY_LAYER_CHAPTER_TOKENS
    for t in sorted(turns, reverse=True):
        full = "\n".join(turns[t])
        if (cost := B.tokens(full)) <= room:
            room -= cost
            kept.append(full)
            continue
        room = 0  # older turns by their summaries only, so the chapter reads in order
        if summary := game.turn_summaries.get(t):
            kept.append(f"[turn {t}, summary] {summary}")
    lines = kept[::-1]
    return (
        f"THE PLAYER CHARACTER: {game.player.name}\n\n"
        "THE CHARACTERS' CARD GOALS AND SECRETS (a goal already over is not listed):\n"
        f"{PLY.items_section(game, character_id) or '(none)'}\n\n"
        "THE CHAPTER AS PLAYED (the player's lines and the story's prose, by turn):\n"
        + ("\n".join(lines) or "(none)")
        + f"\n\nHOW IT ENDED: {game.finale_ending or '(see the last turns)'}"
    )


def chapter_ending(game: GameState, terms: Sequence[str] | None = None) -> str:
    """How the chapter ended, as the arc planner's input opens: the ended arc, its ending, the player's last turns, the
    last scene and the open terms. Also the choice check's evidence (TASK-088.3)."""
    return (
        f"ENDED {_chapter_arc(game)}\nHOW IT ENDED: {game.finale_ending or '(see the story so far)'}\n\n"
        f"THE PLAYER'S LAST TURNS (what they said and did as it ended):\n{last_player_turns(game)}\n\n"
        f"{last_scene(game)}"
        f"{open_terms_section(game, terms)}"
    )


# --- the direction above the chapters (TASK-091) -----------------------------------------------

CARD_INTENT_HEAD = (
    "THE CARD'S INTENT (from ingestion: how the card means its story to unfold and what it is about; a guide to the "
    "order of events, their mood and the themes, never a schedule to keep, a turn count to meet or a reason to hurry):"
)


def card_intent(game: GameState) -> str:
    """The card's pacing notes and themes as ingestion read them (TASK-025, from its kept commit ``2447bf4``): written
    at ingestion and read by no stage of play before (EXP-038.F8.c: Leo's "keep the six days in order … do not
    foreshadow Tuesday on Monday", spent in one night). TASK-091: they go into the first direction and are carried
    with each revision, within ``CARD_INTENT_TOKENS``; not a section of the director's prompt. Empty without them."""
    base = game.base.arc
    notes = base.pacing_notes.strip() if base else ""
    themes = [t.strip() for t in (base.themes if base else []) if t.strip()]
    if not notes and not themes:
        return ""
    lines = ([f"Pacing: {notes}"] if notes else []) + (
        ["Themes: " + "; ".join(themes)] if themes else []
    )
    return f"{CARD_INTENT_HEAD}\n" + _clip("\n".join(lines), CARD_INTENT_TOKENS) + "\n\n"


def _clip(text: str, ceiling: int, *, sentence: bool = False) -> str:
    """``text`` within ``ceiling`` tokens (``budget.tokens``), cut at a word with an ellipsis. ``sentence``: at the
    last sentence's end instead, when that keeps at least four fifths of what fits."""
    if B.tokens(text) <= ceiling:
        return text
    room = ceiling * B.CHARS_PER_TOKEN
    if sentence:
        end = max(text.rfind(m, 0, room) for m in (". ", "! ", "? ", "; "))
        if end >= room * 4 // 5:
            return text[: end + 1].rstrip(";").rstrip() + ("" if text[end] in ".!?" else ".")
    cut = text[: room - 1].rsplit(" ", 1)[0]
    return cut.rstrip(" ,;:.") + "…"


def direction_lines(d: StoryDirection) -> list[str]:
    """The direction as the prompts show it, one part a line."""
    return [
        f"Premise: {d.premise.strip()}",
        f"Central question: {d.central_question.strip()}",
        "Possible endings:",
        *(f"- {e.strip()}" for e in d.possible_endings if e.strip()),
        f"The next chapter's job: {d.next_chapter.strip()}",
    ]


def last_version_lines(d: StoryDirection, chapter: int) -> list[str]:
    """TASK-112.1: the direction's last version as the direction call is shown it. Its job was the one it gave the
    chapter that has now ended (number ``chapter``), so it is shown as that, not as the next chapter's: under that
    label it read as the coming chapter's, and was copied (EXP-123.F6). The other prompts' views are unchanged."""
    return [
        *direction_lines(d)[:-1],
        f"The job it gave chapter {chapter}, which has now ended: {d.next_chapter.strip()}",
    ]


def _fit_parts(parts: Sequence[str], room: int) -> list[str]:
    """``parts`` within ``room`` tokens in all: the longest are cut, each only as far as needed (one ceiling for all,
    the largest that fits), at a sentence's end where one is near."""
    sizes = [B.tokens(p) for p in parts]
    if sum(sizes) <= room:
        return list(parts)
    lo, hi = 1, max(sizes)
    while lo < hi:  # the largest ceiling c with sum(min(size, c)) within the room
        c = (lo + hi + 1) // 2
        lo, hi = (c, hi) if sum(min(s, c) for s in sizes) <= room else (lo, c - 1)
    return [
        p if s <= lo else _clip(p, lo, sentence=True) for p, s in zip(parts, sizes, strict=True)
    ]


def capped_direction(d: StoryDirection) -> StoryDirection:
    """TASK-091: the direction within ``DIRECTION_TOKENS``: the longest parts are cut (``_fit_parts``). TASK-096: at
    most ``DIRECTION_CHOICES`` choices of the ended chapter, the first listed (they are asked for weightiest first);
    the ended chapter's line is dropped: it grounds the answer it is written in, and is kept nowhere."""
    d = d.model_copy(deep=True)
    d.choices_made = [c.strip() for c in d.choices_made if c.strip()][:DIRECTION_CHOICES]
    d.chapter_line = ""
    d.possible_endings = [e.strip() for e in d.possible_endings if e.strip()][:3]
    parts = [
        d.premise.strip(),
        d.central_question.strip(),
        d.next_chapter.strip(),
        *d.possible_endings,
    ]
    # the labels and line breaks, and a token's rounding a part
    labels = B.tokens("\n".join(direction_lines(d))) - sum(B.tokens(x) for x in parts) + len(parts)
    parts = _fit_parts(parts, DIRECTION_TOKENS - labels)
    d.premise, d.central_question, d.next_chapter = parts[:3]
    d.possible_endings = parts[3:]
    return d


def kept_choice_lines(kept: Sequence[KeptChoice]) -> list[str]:
    """TASK-096: the kept choices as the prompts show them, one a line with its chapter, in the order kept."""
    return [f"- (chapter {c.chapter}) {c.choice.strip()}" for c in kept]


def capped_choices(kept: Sequence[KeptChoice]) -> list[KeptChoice]:
    """TASK-096: the kept choices within ``KEPT_CHOICES_TOKENS``. Over it, the last-listed choice of the oldest chapter
    that has more than ``KEPT_CHOICES_A_CHAPTER`` goes first (a close lists its choices weightiest first); when every
    chapter is down to that many, the oldest chapter's last-listed. Nothing is reworded."""
    out = list(kept)

    def size() -> int:
        return B.tokens("\n".join(kept_choice_lines(out)))

    while out and size() > KEPT_CHOICES_TOKENS:
        by_chapter: dict[int, list[int]] = {}
        for i, c in enumerate(out):
            by_chapter.setdefault(c.chapter, []).append(i)
        full = [ch for ch in sorted(by_chapter) if len(by_chapter[ch]) > KEPT_CHOICES_A_CHAPTER]
        out.pop(by_chapter[full[0] if full else min(by_chapter)][-1])
    return out


DIRECTION_HEAD = (
    "THE STORY'S DIRECTION (above the chapters, revised at this close: what the whole story is about, how it could "
    "end and the next chapter's job; a guide to plan the chapter under, never a schedule):"
)


def direction_section(game: GameState) -> str:
    """TASK-091: the direction, whole, with the card's intent, for the arc planner; empty before the first one."""
    d = game.direction
    if d is None:
        return ""
    return f"{DIRECTION_HEAD}\n" + "\n".join(direction_lines(d)) + "\n\n" + card_intent(game)


DIRECTION_EXTRACT_HEAD = "THE STORY ABOVE THIS CHAPTER (its direction; a guide, never a schedule):"


def direction_extract(game: GameState) -> str:
    """TASK-091: the director's extract of the direction, within ``DIRECTION_EXTRACT_TOKENS``: the story's premise and
    question and this chapter's job. Fixed through the chapter, so it sits in the prompt's chapter-static part. Empty
    before the first direction."""
    d = game.direction
    if d is None:
        return ""
    head = (
        B.tokens(f"{DIRECTION_EXTRACT_HEAD}\nPremise: \nQuestion: \nThis chapter's job: \n\n") + 3
    )
    premise, question, job = _fit_parts(
        [d.premise.strip(), d.central_question.strip(), d.next_chapter.strip()],
        DIRECTION_EXTRACT_TOKENS - head,
    )
    return f"{DIRECTION_EXTRACT_HEAD}\nPremise: {premise}\nQuestion: {question}\nThis chapter's job: {job}\n\n"


DIRECTION_SYSTEM = """You keep the direction of an interactive story above its chapters: what the whole story is \
about and how it could end. A chapter has just ended. From the choices made so far, YOUR LAST VERSION (before the \
first revision, THE CARD'S ARC, the story's opening plan), how the chapter ended, its turns and its scenes, write \
the direction as it now stands.
- choices_made, first: the choices the player character made in the ended chapter only, read from all of its turns, \
early ones too; the earlier ones are kept for you in CHOICES MADE SO FAR. At most 6, the weightiest first: a choice that settles a question or closes a way \
forward (a yes or no given, an offer refused or taken, a promise or their word given) comes before a detail of how \
something was done (an errand run, a name put down, a thing given away or kept, a debt paid, whom they told or \
trusted). One short line each. Everything after is written against these and the choices made so far.
- chapter_line: one line saying what the ended chapter did for the story. Say only what its scenes and its ending \
show, and where it ended; when unsure, say less.
- premise: the story's premise as play has made it, in one or two sentences.
- central_question: the one question the whole story turns on, not this chapter's. Keep the last version's unless \
play has changed what the story is about; then say what it turns on now. It is not a question a choice made has \
already answered.
- possible_endings: 2 or 3 ways the whole story could end, one sentence each, saying what the ending turns on (a \
bargain, a truth told or kept, a loss, a price paid) and how it could go. They are possibilities, not a plan, and \
each follows from what the player has done. No ending offers again, reverses or takes back a choice made (so far or \
in the ended chapter); an ending of the card's arc that a choice has closed is dropped, or rewritten to follow from it.
- next_chapter: the next chapter's job in the story, in one or two sentences: what it should put in play or bring \
closer (a pressure, a person, a truth coming out). Write it from where the ended chapter left the story: when that \
chapter did the job YOUR LAST VERSION gave it, the next job is a new one; when it did not, the job may stand, said as \
the story now has it. It never asks to bring out what the story has already brought out (a truth told, a secret \
out, a person met) or to test what a choice made has settled. Never a decision the player must make or be pressed \
into, never an event that must happen, never a schedule.
- Only what the story has: nothing in it says has happened what has not happened, and no ending rests on a person, \
place, event or link between them that is neither in the story nor in the card's arc.
- When THE CARD'S INTENT is given, keep within it: it guides the order of events and their mood, never a schedule.
- Short, plain sentences, within these lengths: each choice at most 20 words, chapter_line 30, premise 40, \
central_question 25, each ending 35, next_chapter 40."""


CHOICES_SO_FAR_HEAD = "CHOICES MADE SO FAR (the earlier chapters', kept as written at each close):"
DIRECTION_TURNS_HEAD = "THE ENDED CHAPTER'S TURNS (what each turn did, oldest first; the last scene's turns are above):"


def direction_turn_lines(game: GameState) -> list[str]:
    """TASK-097.1: the ended chapter's turn summaries, one line a turn, up to the last scene (THE LAST SCENE gives its
    own turns). A choice made mid-scene is in its turn's summary and often not in the scene's (TASK-097, rung 0a: of 27
    weighty missed choices, 19 in the turn's summary, 6 in a scene summary). Within ``DIRECTION_TURNS_TOKENS``, the
    oldest kept: the later turns are nearest the last scene and how it ended."""
    end = game.scene_start_turn or game.turn
    lines = [
        f"[turn {t}] {s.strip()}"
        for t, s in sorted(game.turn_summaries.items())
        if game.chapter_start_turn <= t < end and s.strip()
    ]
    kept: list[str] = []
    used = 0
    for line in lines:
        used += B.tokens(line) + 1
        if used > DIRECTION_TURNS_TOKENS:
            kept.append("(later turns left out; the last scene and how it ended are above)")
            break
        kept.append(line)
    return kept


def direction_user(game: GameState, terms: Sequence[str] | None = None) -> str:
    """TASK-091: the direction call's input: its last version, or at the first close the card's arc (premise, central
    question, possible endings), with the card's intent; how the chapter ended (``chapter_ending``, with the open
    terms); the ended chapter's scene summaries. TASK-096: the choices made so far, kept by the engine, before it.
    TASK-097.1: the ended chapter's turn summaries before its scene summaries. TASK-112.1: the last version's job is
    shown as the one it gave the ended chapter (``last_version_lines``)."""
    made = "\n".join(kept_choice_lines(game.kept_choices)) or "(none yet)"
    if game.direction is not None:
        last = "YOUR LAST VERSION:\n" + "\n".join(last_version_lines(game.direction, game.chapter))
    else:
        arc = game.base.arc or DirectorArc()
        endings = [f"- {e.title}: {e.description}".rstrip(": ") for e in arc.possible_endings]
        last = (
            "THE CARD'S ARC (the story's opening plan; there is no direction yet):\n"
            f"Premise: {arc.premise}\nCentral question: {arc.central_question}\nPossible endings:\n"
            + ("\n".join(endings) or "(none)")
        )
    return (
        f"{CHOICES_SO_FAR_HEAD}\n{made}\n\n{last}\n\n{card_intent(game)}"
        f"{ended_chapter_record(game, terms)}"
    )


def ended_chapter_record(game: GameState, terms: Sequence[str] | None = None) -> str:
    """The ended chapter as the close reads it: how it ended (``chapter_ending``, with the open terms), its turn
    summaries (TASK-097.1) and its scene summaries, and its number. The direction call's input after its own parts
    (TASK-091), and the whole of the came-out call's (TASK-121.3)."""
    scenes = [
        f"Scene {i + 1}: {s}"
        for i, s in enumerate(game.scene_summaries)
        if i >= game.chapter_first_scene
    ]
    return (
        f"{chapter_ending(game, terms)}"
        f"{DIRECTION_TURNS_HEAD}\n" + ("\n".join(direction_turn_lines(game)) or "(none)") + "\n\n"
        "THE ENDED CHAPTER'S SCENES (summaries; its last scene is above):\n"
        + ("\n".join(scenes) or "(none)")
        + f"\n\nThe chapter that ended is number {game.chapter}."
    )


# --- what came out or was done (TASK-121.3) ----------------------------------------------------

CAME_OUT_SYSTEM = """You read how one chapter of an interactive story went, from the engine's record of it. List what \
came out or was done in this chapter that the story must not plan to bring about again: each truth told or admitted \
(who told it, to whom, and what it is), each secret revealed, each person met or brought in for the first time, each \
identity or name made known, each thing found out, and each thing done that stays done: a thing found, built, \
repaired, delivered, read out, counted, paid or handed over, a ruling or a verdict given, terms stated, news told to \
a group (who now knows it). Only what the record shows happened in this chapter, said plainly: not what was hinted, \
guessed, promised, asked for, begun or planned, and not a choice or decision the player made (those are kept \
elsewhere). Name what was told or done, not that something happened ("The miller admitted to Rosa that the \
missing ledger was his brother's", "Hale repaired the north pump and the cellar stayed dry", not "a secret came out"). At \
most 10, one sentence each, the most important first; an empty list when nothing came out or was done.
Then read UNFINISHED MILESTONES OF THE ENDED CHAPTER, the steps its plan had not marked done. In happened, give the id \
of each one whose event the record or WHAT CAME OUT OR WAS DONE EARLIER shows has already happened, in this chapter \
or before it: the truth it asks for already told, the person already met, the thing already done, even if not in the \
milestone's own words or not by the person it names. Not one that is only begun, promised, partly done or still to \
come; when in doubt, leave it out."""

CAME_OUT_EARLIER_HEAD = (
    "WHAT CAME OUT OR WAS DONE EARLIER (in the chapters before this one, as kept at their closes):"
)

CAME_OUT_HEAD = (
    "WHAT HAS COME OUT OR BEEN DONE SO FAR (in play, by chapter: each is known or done. No milestone, central "
    "question or climax asks for one to come out or be done again, and previous_summary never calls one unknown):"
)


def came_out_user(
    earlier: Sequence[CameOut], record: str, unfinished: Sequence[dict[str, str]]
) -> str:
    """TASK-121.3: the came-out call's input: what the earlier closes kept, the ended chapter's record
    (``ended_chapter_record``) and its unfinished milestones (id, title, summary, completion condition), whose ids it
    answers in ``happened`` (TASK-121.2). Built from plain parts, so that a replay of recorded closes builds the same
    text."""
    head = (
        f"{CAME_OUT_EARLIER_HEAD}\n" + "\n".join(came_out_lines(earlier)) + "\n\n"
        if earlier
        else ""
    )
    return f"{head}{record}\n\nUNFINISHED MILESTONES OF THE ENDED CHAPTER:\n" + (
        _json(list(unfinished)) if unfinished else "(none)"
    )


def came_out_lines(kept: Sequence[CameOut]) -> list[str]:
    """TASK-121.3: what came out or was done, as the arc planner is shown it, one a line with its chapter."""
    return [f"- (chapter {c.chapter}) {c.text.strip()}" for c in kept]


def capped_came_out(kept: Sequence[CameOut]) -> list[CameOut]:
    """TASK-121.3: the kept list within ``CAME_OUT_TOKENS``, as ``capped_choices`` caps the choices: over it, the
    last-listed of the oldest chapter that has more than ``CAME_OUT_A_CHAPTER`` goes first (a close lists the most
    important first); when every chapter is down to that many, the oldest chapter's last-listed. Nothing is
    reworded."""
    out = list(kept)

    def size() -> int:
        return B.tokens("\n".join(came_out_lines(out)))

    while out and size() > CAME_OUT_TOKENS:
        by_chapter: dict[int, list[int]] = {}
        for i, c in enumerate(out):
            by_chapter.setdefault(c.chapter, []).append(i)
        full = [ch for ch in sorted(by_chapter) if len(by_chapter[ch]) > CAME_OUT_A_CHAPTER]
        out.pop(by_chapter[full[0] if full else min(by_chapter)][-1])
    return out


def came_out_section(game: GameState) -> str:
    """TASK-121.3: the kept list for the arc planner, before the unfinished milestones; empty while nothing is kept
    (before the first close, or a game saved before TASK-121)."""
    if not game.came_out:
        return ""
    return f"{CAME_OUT_HEAD}\n" + "\n".join(came_out_lines(game.came_out)) + "\n\n"


CHOICE_CHECK_SYSTEM = """You check the plan for the next chapter of an interactive story against how the last chapter \
ended. A choice the player character made in the ended chapter (a yes or no given, a name put down or refused, who \
speaks or signs, a thing given away or kept, a debt paid) is made. The new chapter may ask what follows from it, raise \
its cost, or have others react to it; it must not put the same choice to the player again as if it were still open.
Read the ending's evidence and list the choices the player made in it. Then read the plan's central question, each \
milestone and each possible ending, and name every one that puts one of those choices back to the player as still \
open: asks them again to say yes or no to the same thing, to sign or not, to choose again who speaks, or offers an \
ending in which the choice is taken back. A new decision about something new is fine; a decision that only follows \
from the choice is fine. When in doubt, it is fine."""


def choice_check_user(ending: str, arc: DirectorArc) -> str:
    """TASK-088.3: the choice check's input: how the chapter ended (``chapter_ending``) and the plan's questions."""
    lines = [f"CENTRAL QUESTION: {arc.central_question}", "MILESTONES:"]
    lines += [
        f"- '{m.title}': {m.summary} | done when: {m.completion_condition}" for m in arc.milestones
    ]
    lines += [
        "POSSIBLE ENDINGS:",
        *(f"- '{e.title}': {e.description}" for e in arc.possible_endings),
    ]
    return f"THE ENDING'S EVIDENCE:\n{ending.strip()}\n\nTHE PLAN:\n" + "\n".join(lines)


DIRECTION_CHECK_SYSTEM = """You check the direction of an interactive story (its central question and how the whole \
story could end) against the choices the player character has made. A choice made (a yes or no given, an offer \
refused or taken, a name put down or refused, who speaks or signs, a thing given away or kept, a debt paid, a word \
given) is made. An ending may follow from it, raise its cost, or have others react to it; it must not put the same \
choice to the player again as if it were still open, nor end the story by taking it back.
Read the choices made so far and the ended chapter's evidence, and list the choices. Then read the central question \
and each possible ending, and name every one that puts one of those choices back as still open: asks again the \
question a choice answered, offers again an offer refused (or its like from someone else), or has the story end with \
a choice reversed, a refusal turned to a yes, a word broken as the way out. A new decision about something new is \
fine; an ending that only follows from the choice is fine. When in doubt, it is fine."""


def direction_check_user(
    ending: str, direction: StoryDirection, kept: Sequence[KeptChoice] = (), chapter: int = 0
) -> str:
    """TASK-091: the direction's choice check's input: the choices made so far, how the chapter ended
    (``chapter_ending``), and the direction's question and endings, numbered. TASK-096: the choices are the engine's
    kept list and the ended chapter's as this answer lists them."""
    made = kept_choice_lines(kept) + [
        f"- (chapter {chapter}) {c.strip()}" for c in direction.choices_made if c.strip()
    ]
    endings = [f"- ending {i}: {e}" for i, e in enumerate(direction.possible_endings, 1)]
    return (
        f"THE CHOICES MADE SO FAR:\n{chr(10).join(made) or '(none listed)'}\n\n"
        f"THE ENDED CHAPTER'S EVIDENCE:\n{ending.strip()}\n\n"
        f"THE DIRECTION:\nCENTRAL QUESTION: {direction.central_question}\nPOSSIBLE ENDINGS:\n"
        + ("\n".join(endings) or "(none)")
    )


_CARRIED_TAG = re.compile(r"\s*\((?:carried|continued)[^)]*\)\s*$", re.IGNORECASE)


def _same_milestone(a: Milestone, b: Milestone) -> bool:
    """The same milestone planned again: its completion condition word for word (the planner carries one "with its
    completion condition unchanged"), or its title (less a "(carried from …)" tag)."""

    def title(m: Milestone) -> str:
        return _CARRIED_TAG.sub("", m.title).strip().lower()

    return a.completion_condition.strip() == b.completion_condition.strip() or (
        bool(title(a)) and title(a) == title(b)
    )


def times_carried(game: GameState, m: Milestone) -> int:
    """TASK-107.3: how many closes in a row have carried ``m`` (a milestone of the chapter now ending) into its
    chapter: the earlier chapters, latest first, whose arc has it too. Read from the chapters' arcs, so no mark is
    kept (EXP-122: SOLSTICE's deposit in four chapters running, Thistle's account of the forgiven debt in three)."""
    n = 0
    for c in reversed(game.chapters):
        if not any(_same_milestone(m, x) for x in c.arc.milestones):
            break
        n += 1
    return n


WAITING_HEAD = (
    "WAITING TO COME IN (people the player added who are not in the story yet, the longest waiting first; CHARACTERS "
    "NOW has their record and where they are):"
)
WAITING_RULE = """Give each of them a way into the new chapter in entries, as a step of its plan: how they come in (they arrive, a \
message from them comes, a trace of what they have been doing turns up, or someone tied to them brings them up), \
with which milestone or before it, and why now. The way in starts from where their record has them and what they \
are doing there: a person far from the scene sends word, or comes after a journey the chapter gives time for, \
never at the door straight from far away. They know only what their record has and what could have reached them \
there, and they act on their own goals and keep their own secrets. The way in is light: it puts no decision or \
demand to the player, settles nothing, and is neither the chapter's climax nor a condition of it; a date the \
card's calendar sets stands. You may hold one of them for this chapter, with the reason, only when the chapter \
cannot have them; one held at the last close is not held again."""


def waiting_section(game: GameState) -> str:
    """TASK-120.1: the waiting people this close's plan gives a way in, and the rule ("" when nobody waits)."""
    who = H.to_plan(game)
    if not who:
        return ""
    lines = []
    for cid in who:
        added = game.npc_state[cid].added_turn
        lines.append(
            f"- id={cid} | {H.name(game, cid)}: added at turn {added}, waiting {game.turn - added} turns"
            + (
                "; held at the last close, so not held again"
                if H.held_at_last_close(game, cid)
                else ""
            )
        )
    return f"{WAITING_HEAD}\n" + "\n".join(lines) + f"\n{WAITING_RULE}\n\n"


def chapter_user(game: GameState, terms: Sequence[str] | None = None) -> str:
    used = set(game.used_surprise_ids)
    waiting = waiting_ids(game)
    npcs = [
        PLY.view(game, c)  # TASK-092: with the play layer
        | game.npc_state[c.id].model_dump(
            include={"mood", "stance_toward_player", "current_intent"}
        )
        | (  # TASK-116.3
            {"not_in_the_story_yet": NOT_YET_MET, "whereabouts": game.npc_state[c.id].whereabouts}
            if c.id in waiting
            else {}
        )
        for c in cast(game)
        if c.id in game.npc_state
    ]
    unfinished = [
        m.model_dump(include={"id", "title", "summary", "completion_condition"})
        | {"status": game.milestone_status.get(m.id, MilestoneStatus.PENDING)}
        | ({"carried_over_before": n} if (n := times_carried(game, m)) else {})  # TASK-107.3
        for m in game.arc.milestones
        if game.milestone_status.get(m.id, MilestoneStatus.PENDING) in OPEN_MILESTONES
    ]
    return (
        f"{chapter_ending(game, terms)}"
        f"{direction_section(game)}"  # TASK-091
        f"{came_out_section(game)}"  # TASK-121.3
        f"UNFINISHED MILESTONES OF THE ENDED CHAPTER:\n{_json(unfinished) if unfinished else '(none — all were reached)'}\n\n"
        f"ITS POSSIBLE ENDINGS (as planned):\n{_json([e.model_dump(include={'title', 'description'}) for e in game.arc.possible_endings])}\n\n"
        f"STORY SO FAR:\n{scene_history(game)}\n\nTHREADS:\n{_json(thread_list(game))}\n\n"
        f"UNUSED SURPRISES:\n{_json([s.model_dump(include={'id', 'title', 'description'}) for s in game.arc.surprises if s.id not in used])}\n\n"
        f"OPEN QUESTIONS:\n{_json(game.arc.open_questions)}\n\nCHARACTERS NOW (private):\n{_json(npcs)}\n\n"
        f"CURRENT SCENE:\n{public_scene(game)}\n\n"
        + (
            f"PLACES (ids for scene.place_id):\n{places}\n\n"
            if (places := places_list(game))
            else ""
        )  # TASK-043.1
        + (f"{calendar}\n\n" if (calendar := _chapter_calendar(game)) else "")  # TASK-034
        + waiting_section(game)  # TASK-120.1
        + f"The new chapter is number {game.chapter + 1}; use '{game.chapter + 1}' for {{n}} in new ids."
    )


def _chapter_calendar(game: GameState) -> str:
    """TASK-034: the calendar for the next chapter's arc, with the day it opens on ("" without a calendar)."""
    calendar = cal.active(game)
    if calendar is None:
        return ""
    day = cal.opening_day(game)
    played = list(game.calendar_played)
    if (
        day > game.calendar_day
    ):  # TASK-101: the day may turn at the close, unless the player has begun something
        today, nxt = calendar.days[game.calendar_day].name, calendar.days[day].name
        return (
            f"{cal.plan_section(calendar, game.calendar_day, played)}\n"
            f"THE NEW CHAPTER OPENS ON {today.upper()} OR {nxt.upper()} (today's events have all been played): on "
            f"{today} when the ended chapter's last turns leave the player in something begun there (the opening scene "
            f"is that moment, and {nxt}'s events wait until the player lets the time pass); else on {nxt}. Its "
            "scene.time names that day."
        )
    why = "events are still due today" if cal.due(game) else "it is the calendar's last day"
    return (
        f"{cal.plan_section(calendar, day, played)}\n"
        f"THE NEW CHAPTER OPENS ON {calendar.days[day].name.upper()} ({why}): its scene.time names that day."
    )


# --- the asks list (TASK-022) --------------------------------------------------------------------------------------

ASKS_SYSTEM = """You keep a ledger for an interactive story engine: for each non-player character, every demand, \
question, request, offer, condition or procedure that character has put to someone, and what came of it. You are \
given the lists as last built, if there are any, and the turn log of the turns since. Return every character's list \
brought up to date:
- Keep each item of the last lists as it is (its words, its first turn, its count and its status) unless the new \
turns change it. Status: answered (someone gave the answer or did what was asked), refused (it was declined), done \
(the character got it or did it), dropped (the character let it go), open (none of these yet). When the new turns \
decide an item, change its status and give the outcome with the turn. Something agreed but not yet carried out (a \
promise, an offer accepted, a thing to be brought or sent) is still open: say in the outcome that it was agreed.
- The same point put again is the same item: count one more time, and never add it twice.
- Add every new point the turns put, with the turn each was first put.
- Keep at most six items per character, the open and most pressed first. To make room for a new point, leave out \
the oldest settled items first; never leave out an open item the new turns put or pressed.
Leave out small talk. Facts only, from the lists and the log; never guess."""

ASKS_KEEP_TURNS = 4  # turns of the log a tight budget still keeps (the oldest go first)

ASKS_DIRECTOR_HEAD = (
    "WHAT EACH NPC HAS ASKED FOR, AND WHAT CAME OF IT (kept by the engine; answered, refused, done or dropped "
    "points are settled):"
)
ASKS_ACTOR_HEAD = "WHAT YOU HAVE ALREADY ASKED FOR, AND WHAT CAME OF IT (answered, refused, done or dropped points are settled):"


def ask_lines(items: Sequence[AskItem]) -> list[str]:
    return [
        f"- {a.what} (first put at T{a.first_turn}"
        + (f", put {a.times_since} more times" if a.times_since else "")
        + f") — {a.status}: {a.outcome}"
        for a in items
    ]


def asks_lists(game: GameState, whole: set[str] | None = None) -> str:
    """Every character's list, under its id; characters with no items are left out. ``whole``: the characters
    whose whole list is shown, the others' open items only, the ``ASKS_AWAY_ITEMS`` first put most recently of them
    all, and a count line for the rest (TASK-065, decision 5)."""
    away = [
        (a.first_turn, n, k)
        for n, (cid, items) in enumerate(game.asks.items())
        if whole is not None and cid not in whole
        for k, a in enumerate(items)
        if a.status == AskStatus.OPEN
    ]
    newest = sorted(away, reverse=True)[:ASKS_AWAY_ITEMS]
    kept = {(n, k) for _, n, k in newest}
    rows = []
    for n, (cid, items) in enumerate(game.asks.items()):
        shown = (
            items
            if whole is None or cid in whole
            else [a for k, a in enumerate(items) if (n, k) in kept]
        )
        if shown:
            rows += [f"{cid}:", *(f"  {x}" for x in ask_lines(shown))]
    if len(away) > len(newest):
        rows.append(
            f"(…{len(away) - len(newest)} older open items of people not about, not listed)"
        )
    return "\n".join(rows)


def asks_note(game: GameState) -> str:
    """The director's view of every character's list; empty when no list has items. TASK-065.6: the whole list
    for the characters present or in an event of the last ``ASKS_RECENT_TURNS`` turns, the others' open items."""
    recent = set(game.scene.present_character_ids)
    for e in game.ledger:
        if e.turn > game.turn - ASKS_RECENT_TURNS:
            recent.update(e.actor_ids, e.witness_ids)
    rows = asks_lists(game, recent)
    return f"{ASKS_DIRECTOR_HEAD}\n{rows}\n\n" if rows else ""


def own_asks(game: GameState, cid: str) -> str:
    """An actor's own list; empty until the list was first built."""
    if game.asks_turn < 0:
        return ""
    lines = ask_lines(game.asks.get(cid, []))
    return f"{ASKS_ACTOR_HEAD}\n" + ("\n".join(lines) or "(nothing yet)") + "\n\n"


def asks_log(game: GameState, since: int = 0) -> list[str]:
    """Every turn after ``since`` up to this one, one item each: the player's input and the turn's ledger events."""
    said = {e.turn: " ".join(e.text.split()) for e in game.transcript if e.kind == EntryKind.PLAYER}
    events: dict[int, list[str]] = {}
    for e in game.ledger:
        if e.source != EventSource.SEED and since < e.turn <= game.turn:
            events.setdefault(e.turn, []).append(
                f"T{e.turn} [{', '.join(e.actor_ids) or 'world'}] {e.description}"
            )
    return [
        "\n".join([f"T{t} player: {said.get(t, '')}", *events.get(t, [])])
        for t in range(since + 1, game.turn + 1)
        if t in said or t in events
    ]


def asks_user(game: GameState, budget: int = 0) -> str:
    """The cast, the lists as last built and the log of the turns since (TASK-064), so the prompt does not grow with
    the game; a list never built gets the whole log. ``budget``: the prompt's token budget (``budget.fit``; 0: none);
    a log over it gives up its oldest turns."""
    people = "\n".join(f"- id={c.id} | {c.name}" for c in cast(game))
    since = game.asks_turn
    if since < 0:
        lists, head = [], f"TURN LOG (turns before T{game.turn + 1}):\n"
    else:
        rows = asks_lists(game) or "(no points yet)"
        lists = [B.Section(f"THE LISTS AS LAST BUILT (at T{since}):\n{rows}\n\n")]
        head = f"TURN LOG (the turns since, T{since + 1} to T{game.turn}):\n"
    return B.fit(
        [
            B.Section(f"CHARACTERS:\n{people}\n\n"),
            *lists,
            B.Section(
                head,
                asks_log(game, max(since, 0)),
                "\n",
                priority=1,
                keep=ASKS_KEEP_TURNS,
                omitted=lambda n: f"(…{n} earlier turns left out)",
                empty="(nothing yet)",
            ),
        ],
        budget,
    )


# --- consolidation at scene close (TASK-055) ----------------------------------------------------------------------

CONSOLIDATE_SYSTEM = """You keep the memory of {name}, a character in an interactive story. A scene has just ended. \
From what {name} knows of it (the numbered events, which are all {name} knows), write the one to five things {name} \
will carry from it: who the others are, when {name} learns it (a name, where they come from, what they do), and \
above all what {player} (the player) said about themselves; what was promised, owed, agreed or refused; what someone \
revealed, admitted or lied about; what changed between {name} and the others; what {name} learnt or now means to do. \
Leave out gestures, poses and small talk, and what {name}'s earlier memories already hold.

- Write each memory as {name} would carry it, in the third person, in one or two sentences, with the names, numbers, \
sums, codes and times exactly as the events have them.
- What someone said stays what they said: "Mara said the debt was paid", not "the debt was paid". If it rests on \
what someone said and the scene does not confirm it, give that speaker's number in claim_by; otherwise 0.
- Only what the events (and what {name} perceived of {player}) say: never add a detail, a name or a reason they do \
not have.
- Who said or did what, and to whom, exactly as the events have it: a line stays its speaker's, and a private word \
was said only to those the event names.
- No motive, aim or outcome the events do not state, and no step they do not show: an offer is not an agreement \
until the events show it accepted, and an act stays as far as the events take it.
- sources: the numbers of the events each memory comes from, at least one. about: the numbers of the people it is \
about (from the people list).
- importance: 1 for a passing detail, 5 for something {name} will want to remember, 10 for what changes what {name} \
will do."""


def consolidate_system(game: GameState, cid: str) -> str:
    return CONSOLIDATE_SYSTEM.format(name=name_of(game, cid), player=game.player.name)


def consolidate_user(
    game: GameState,
    cid: str,
    scene: int,
    events: Sequence[EventRecord],
    people: Sequence[str],
    perceived: Sequence[str],
    earlier: Sequence[MemoryRecord],
) -> str:
    """One character's consolidation request (``memory.build``): who it is, the people in what it knows, its latest
    memories, what it perceived of the player, and the scene's events it knows, numbered."""
    name = name_of(game, cid)
    c = characters(game).get(cid)
    rt = game.npc_state.get(cid)
    sheet = f"{name}: {c.summary if c else ''}".strip()
    if rt and rt.stance_toward_player:
        sheet += f"\nStance toward {game.player.name}: {rt.stance_toward_player}"
    roster = []
    for i, p in enumerate(people, 1):
        role = " (you)" if p == cid else " (the player)" if p == PLAYER_ID else ""
        roster.append(f"{i}. {name_of(game, p)}{role}")
    lines = []
    for i, e in enumerate(events, 1):
        tags = [f"turn {e.turn}"] + (["told to you"] if e.source == EventSource.REVEAL else [])
        tags += [] if e.public else ["private"]
        lines.append(f"{i}. [{', '.join(tags)}] {e.description}")
    memories = "\n".join(f"- (scene {m.scene + 1}) {m.text}" for m in earlier)
    seen = "\n".join(f"- {x}" for x in perceived)
    return (
        f"WHO YOU KEEP THE MEMORY OF:\n{sheet}\n\nPEOPLE:\n" + "\n".join(roster) + "\n\n"
        f"{name.upper()}'S LATEST MEMORIES OF EARLIER SCENES:\n{memories or '(none yet)'}\n\n"
        f"WHAT {name.upper()} PERCEIVED OF {game.player.name.upper()} IN THIS SCENE:\n{seen or '(nothing)'}\n\n"
        f"THE SCENE THAT ENDED (scene {scene + 1}), AS {name.upper()} KNOWS IT:\n"
        + "\n".join(lines)
    )
