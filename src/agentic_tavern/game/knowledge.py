"""Who knows and perceives what: the epistemic rules the prompts are built on.

The ledger is the authority for what happened; ``game.knowledge`` says who knows each event (witnesses, actors,
reveal recipients). This module decides what a role may be shown: the events a character remembers (capped, and
with ``[memory] recall`` partly recalled by similarity), what an NPC perceived of the player's turn and of the
transcript, what it can see the player carry, and which earlier events back an NPC's recall. ``prompts.py`` only
turns these into text.
"""

import functools
import math
import re
import unicodedata
from typing import TYPE_CHECKING, NamedTuple

from agentic_tavern.models import PLAYER_ID

from .enums import EntryKind, EventSource

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from agentic_tavern.settings import GameSettings, MemorySettings

    from .llm_schemas import ActorProposal, CarriedItem, PlayerAction, UnshownEvent
    from .state import Entry, EventRecord, GameState, MemoryRecord, StruckEvent

WHO_KNOWS_EVENTS = 15  # private events listed for the director and adjudicator
# TASK-071: the reveals made to a character that its actor prompt always lists, the newest; older ones are known like
# any other event (the recent window, the recall)
ALWAYS_REVEALS = 20
EVIDENCE_EVENTS = 3  # per proposing NPC: earlier player-established events shown to the adjudicator
# Summed idf of the words a proposal shares with an event: at least this much (a few rare words), and at least this
# share of the best event's score. A recalled fact stands well above the rest (0.3.1 + NLP games: 35 vs 17).
EVIDENCE_MIN_SCORE = 8.0
EVIDENCE_RELATIVE = 0.5
# TASK-087: before those, the first telling of each coined word the NPC says (``first_tellings``), at most this many
EVIDENCE_COINED = 4
# A character saying it does not remember, or that the player never told it something. Listed only within its scene:
# carried on as memory, a (possibly mistaken) denial outlives the fact it denies (0.3.1 + NLP long games).
MEMORY_DENIAL = re.compile(
    r"\b(?:(?:does|did|do|can|could)(?: not|n't)|cannot) (?:remember|recall)\b"
    r"|\bnever (?:told|said|mentioned|named|gave|shared|spoke|heard)\b"
    r"|\bno (?:clear )?(?:memory|recollection)\b",
    re.IGNORECASE,
)
_WORD = re.compile(r"[A-Za-z][A-Za-z'-]{3,}")


# --- perception ---------------------------------------------------------------------------------


def perceived_by(action: PlayerAction, cid: str) -> str:
    """What NPC ``cid`` perceives of the player's turn (empty: nothing). Never the raw input: it may hold whispers,
    hidden actions, thoughts and OOC remarks."""
    seen = action.observable_by_npcs.strip()
    private = action.private_speech.strip()
    if private and cid in action.private_to_ids:
        return f"{seen} (privately, to you) {private}".strip()
    if not seen and not private:
        # the interpreter left it empty; the summary may hold a whisper, so only without one
        return action.summary
    return seen


def seen_by(e: Entry, viewer: str | None) -> str:
    """The entry's text as ``viewer`` perceived it (player entries record what each NPC perceived since 0.3.1)."""
    if viewer and e.kind == EntryKind.PLAYER and e.perceived:
        return e.perceived.get(viewer, "")
    return e.text


def witnessed(e: Entry, viewer: str | None) -> bool:
    """Whether ``viewer`` (None: an omniscient role) perceived anything of the entry."""
    return viewer is None or (viewer in e.audience and bool(seen_by(e, viewer)))


def carried_items(game: GameState, viewer: str | None = None) -> list[CarriedItem]:
    """What the player is known to carry, as ``viewer`` may know it: an NPC sees only what is not concealed. Assumed
    items (implied by the card, never stated by the player) are not established: see ``assumed_items``."""
    items = [i for i in game.inventory if not i.assumed]
    if viewer and viewer != PLAYER_ID:
        return [i for i in items if not i.concealed]
    return items


def assumed_items(game: GameState) -> list[CarriedItem]:
    """Items the engine assumed the player has (for planner roles only): the player may confirm or deny them."""
    return [i for i in game.inventory if i.assumed]


def knowers(e: EventRecord) -> list[str]:
    return sorted({*e.witness_ids, *e.actor_ids})


def beat_events(game: GameState) -> list[EventRecord]:
    """This turn's accepted events, as commit recorded them (TASK-060: what the continuity check is given)."""
    return [e for e in game.ledger if e.turn == game.turn and e.source != EventSource.SEED]


def player_knows(e: EventRecord) -> bool:
    """The player was there for ``e`` (a witness or an actor): the prose, told from their view, should show it."""
    return PLAYER_ID in knowers(e)


QUOTE_COVER = 0.5  # TASK-060 (EXP-094): at least this share of a strike's quoted words must be in the event's text


def quote_in_event(quote: str, description: str) -> bool:
    """The editor's quote is from this event (an id it gave by mistake has another event's words, EXP-094)."""
    q = _words(quote)
    return bool(q) and len(q & _words(description)) / len(q) >= QUOTE_COVER


SHOWN_COVER = 0.8  # TASK-060: at least this share of a correction's words must come from the event or the turn's text


def _flat(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s]", " ", text.lower()).split())


def correction_ok(u: UnshownEvent, description: str, context: str = "") -> bool:
    """The review's ``shown`` text is the event brought down to what the prose shows: no longer than the event, nearly
    all its words the event's own or the turn's (``context``: the player's input and the prose; EXP-095: a correction
    often takes the prose's wording), not the event unchanged, and without the quoted words (the unshown part is
    gone)."""
    s = _words(u.shown)
    flat, quote = _flat(u.shown), _flat(u.quote)
    return (
        bool(s)
        and bool(quote)
        and len(u.shown.strip()) <= len(description.strip())
        and flat != _flat(description)
        and quote not in flat
        and len(s & (_words(description) | _words(context))) / len(s) >= SHOWN_COVER
    )


def strike(
    game: GameState, unshown: Sequence[UnshownEvent], context: str = ""
) -> tuple[list[StruckEvent], list[UnshownEvent]]:
    """TASK-060: correct or strike the named events of this turn, and keep the adjudicator's text in
    ``game.struck_events``. A named event with a ``shown`` text that passes ``correction_ok`` keeps its id, its
    knowers and its place, with that text; one with none (nothing of it is shown) leaves the ledger and every
    character's knowledge. Only an event of this turn the player knows is touched, never the player's own (their
    input shows it), and only when the quote is the event's own words; any other id is ignored. Returns (the records,
    the named events kept as they were because their correction did not hold). ``context``: the turn's input and
    prose, for ``correction_ok``."""
    from .state import StruckEvent  # noqa: PLC0415 - this module imports state for type checking only

    candidates = {
        e.id: e for e in beat_events(game) if player_knows(e) and e.source != EventSource.PLAYER
    }
    done: list[StruckEvent] = []
    kept: list[UnshownEvent] = []
    for u in unshown:
        e = candidates.pop(u.id.strip().strip("[]"), None)
        if e is None or not quote_in_event(u.quote, e.description):
            continue
        holders = sorted(cid for cid, ids in game.knowledge.items() if e.id in ids)
        if u.shown.strip():
            if not correction_ok(u, e.description, context):
                kept.append(u)
                continue
            rec = StruckEvent(
                event=e.model_copy(),
                kind=u.kind,
                quote=u.quote,
                shown=u.shown.strip(),
                knowers=holders,
            )
            e.description = rec.shown
        else:
            for cid in holders:
                game.knowledge[cid] = [i for i in game.knowledge[cid] if i != e.id]
            game.ledger = [x for x in game.ledger if x.id != e.id]
            rec = StruckEvent(event=e, kind=u.kind, quote=u.quote, knowers=holders)
        game.struck_events.append(rec)
        done.append(rec)
    return done, kept


def private_events(game: GameState) -> list[EventRecord]:
    """The most recent private events (for the omniscient roles, so they respect who knows them)."""
    return [e for e in game.ledger if not e.public and e.source != EventSource.SEED][
        -WHO_KNOWS_EVENTS:
    ]


# --- memory -------------------------------------------------------------------------------------


def memory_denial(e: EventRecord) -> bool:
    """An event in which a character (not the player) says it does not remember, or was never told, something."""
    return e.source != EventSource.PLAYER and bool(MEMORY_DENIAL.search(e.description))


def known(game: GameState, cid: str) -> tuple[list[EventRecord], set[str], list[EventRecord]]:
    """(the events ``cid`` knows in ledger order, the ids always listed: seed events and the ``ALWAYS_REVEALS``
    newest reveals made to it, the rest).

    Memory denials from earlier scenes are left out: within its scene a denial is part of the conversation; carried
    on, it makes the character keep denying what it was told.
    """
    ids = set(game.knowledge.get(cid, []))
    events = [
        e
        for e in game.ledger
        if e.id in ids and (e.scene == game.scene_index or not memory_denial(e))
    ]
    reveals = [e.id for e in events if e.source == EventSource.REVEAL]
    always = {e.id for e in events if e.source == EventSource.SEED}
    always |= set(reveals[-ALWAYS_REVEALS:])
    return events, always, [e for e in events if e.id not in always]


MIN_NAME_PART = 3  # shorter parts of a name ("Jo", initials) do not count as naming someone
# honorifics never identify a person on their own ("Mrs." in "Mrs. Pell")
_TITLES = {"mr", "mrs", "ms", "miss", "dr", "sir", "lady", "lord", "madam", "master", "the"}


def mentioning(game: GameState, cid: str, name: str) -> list[EventRecord]:
    """The ledger events that name ``name`` (in full or by a part of it) but that ``cid`` does not know: what the
    story says about them behind their back (0.4.1: a person made an actor must fit it)."""
    knows = set(game.knowledge.get(cid, []))
    pattern = name_pattern(name)
    return [e for e in game.ledger if e.id not in knows and pattern.search(e.description)]


def name_pattern(name: str) -> re.Pattern[str]:
    """A name in full or by a part of it (``MIN_NAME_PART`` letters or more, not an honorific)."""
    parts = [
        p
        for p in re.findall(r"[\w'-]+", name)
        if len(p) >= MIN_NAME_PART and p.lower() not in _TITLES
    ] or [name]
    return re.compile(
        "|".join(rf"(?<!\w){re.escape(p)}(?!\w)" for p in [name, *parts]), re.IGNORECASE
    )


def memories_shown(
    game: GameState,
    cid: str,
    listed: Sequence[EventRecord],
    always: set[str],
    event_size: Callable[[EventRecord], int],
    memory_size: Callable[[MemoryRecord], int],
    overhead: int = 0,
) -> tuple[list[EventRecord], list[MemoryRecord]]:
    """TASK-055 (``[memory] consolidation``): of the events an actor's prompt lists (``listed_events``), those it
    keeps raw, and the memories shown in place of the others.

    TASK-082: a memory takes the place of raw events by size, not one for one. The events it may replace are those
    of scenes the character has memories of (never the always-listed ones, nor the current scene's, which has none
    yet); their sizes (``event_size``, ``memory_size``: a line's length as the prompt renders it) are the memories'
    room. The memories go in the most important first, among equals the most recent, each that still fits
    (``overhead``, what the memories' section adds besides its lines, counts first); then the replaceable events give
    way oldest first until what they free covers the memories (``give_way``). So the memories and the events left are
    never larger than the events alone. The memories are returned in the order they were made."""
    mine = [m for m in game.memories if m.character_id == cid]
    scenes = {m.scene for m in mine}
    movable = [e for e in listed if e.id not in always and e.scene in scenes]
    room = sum(event_size(e) for e in movable)
    order = {m.id: i for i, m in enumerate(mine)}
    best: list[MemoryRecord] = []
    spent = overhead
    for m in sorted(mine, key=lambda m: (-m.importance, -order[m.id])):
        if spent + memory_size(m) <= room:
            best.append(m)
            spent += memory_size(m)
    if not best:
        return list(listed), []
    gone = give_way(movable, spent, event_size)
    return [e for e in listed if e.id not in gone], sorted(best, key=lambda m: order[m.id])


def give_way(
    events: Sequence[EventRecord], need: int, size: Callable[[EventRecord], int]
) -> set[str]:
    """TASK-082: the ids of the first of ``events`` (oldest first) whose sizes together cover ``need`` (all of them
    if they do not)."""
    gone: set[str] = set()
    freed = 0
    for e in events:
        if freed >= need:
            break
        gone.add(e.id)
        freed += size(e)
    return gone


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
    game: GameState, cid: str, settings: GameSettings, memory: MemorySettings
) -> tuple[list[EventRecord], int]:
    """[memory] recall: the older events ``cid`` knows that its recent window leaves out, and how many of them to recall.

    The budget is the [game] cap's: the recalled events fill what the cap would have listed beyond the (shorter)
    recent window, so the prompt stays the same size and only the selection changes.
    """
    _, _, rest = known(game, cid)
    dropped = _recent_window(rest, memory.recall_recent, memory.recall_chunk)
    budget = len(_capped(rest, cid, settings))
    return rest[:dropped], max(0, budget - (len(rest) - dropped))


def listed_events(
    game: GameState,
    cid: str,
    settings: GameSettings,
    memory: MemorySettings,
    recalled: Sequence[EventRecord] | None = None,
) -> tuple[list[EventRecord], int]:
    """The events a character's actor prompt lists as known, in ledger order, and how many it leaves out.

    Always kept: seed events (backstory knowledge) and the newest reveals made to the character (``known``). Of the
    rest, the recent ones (between actor_recent_events - actor_event_chunk + 1 and actor_recent_events of them: older
    events are dropped a whole chunk at a time, so the list only grows at its end between drops and a server's prefix
    cache keeps matching), plus the actor_own_events most recent dropped ones the character acted in itself (``[game]``).

    ``recalled`` (``[memory] recall``; None: off): the recent window is ``recall_recent`` events instead; the recalled
    older events are listed apart (and counted as left out here, so the count does not change the cached prefix).
    """
    events, always, rest = known(game, cid)
    if recalled is None:
        keep = always | {e.id for e in _capped(rest, cid, settings)}
    else:
        dropped = _recent_window(rest, memory.recall_recent, memory.recall_chunk)
        keep = always | {e.id for e in rest[dropped:]}
    listed = [e for e in events if e.id in keep]
    return listed, len(events) - len(listed)


# --- evidence for an NPC's recall ---------------------------------------------------------------


def _words(text: str) -> set[str]:
    return {w.lower().removesuffix("'s") for w in _WORD.findall(text)}


def proposal_evidence(game: GameState, cid: str, proposal: ActorProposal) -> list[EventRecord]:
    """The earlier player-established events ``cid`` knows that its proposal draws on, best first.

    The adjudicator sees only summaries of earlier scenes; without these it rejected an NPC's correct recall of what
    the player told it as "never established" (0.3.1 + NLP long games). Lexical: the words the proposal shares with
    an event, weighted by their rarity (idf) among the NPC's known events, so names and coined terms count and
    "Mira says" does not.
    """
    events = [
        e for e in known(game, cid)[0] if PLAYER_ID in e.actor_ids and e.source != EventSource.SEED
    ]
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
    best = [e for score, e in scored[:EVIDENCE_EVENTS] if score >= floor]
    first = first_tellings(game, proposal, events, docs, df)
    return [*first, *(e for e in best if e not in first)]


def first_tellings(
    game: GameState,
    proposal: ActorProposal,
    events: Sequence[EventRecord],
    docs: Sequence[set[str]],
    df: dict[str, int],
) -> list[EventRecord]:
    """TASK-087: for each coined word the NPC says (``distinctive`` in its speech, key phrase, exact words, action and
    reveals, a character's name aside), the oldest of ``events`` that holds it: where the player first said it. The
    rarest words first, at most ``EVIDENCE_COINED``.

    The summed-rarity ranking above misses that event when the word is repeated in play (re-asked, restated) and the
    proposal is long: an actor that said the plant had it rejected or dropped by the adjudicator in 61 of EXP-107's
    probe turns, each time with the plant event missing from NPC MEMORY, and kept it in 88 % of replayed calls with the
    event listed (EXP-108)."""
    said = " ".join(
        [
            proposal.speech_intent,
            proposal.key_phrase,
            proposal.exact_words,
            proposal.action,
            *(r.fact for r in proposal.reveals),
        ]
    )
    names = _words(game.player.name)
    for c in [*game.base.characters, *game.extras]:
        names |= _words(c.name)
    coined = sorted(
        (w for w in distinctive(said, initial=True) - names if df.get(w)), key=lambda w: (df[w], w)
    )
    out: list[EventRecord] = []
    for w in coined:
        e = next(e for e, d in zip(events, docs, strict=True) if w in d)
        if e not in out:
            out.append(e)
        if len(out) == EVIDENCE_COINED:
            break
    return out


# --- the leak guard (TASK-055.3) ------------------------------------------------------------------
# One function of a viewer and a text, for every reader of per-viewer text (memories now; held facts, budgeted
# retrieval and per-character summaries later, RES-006 §6). It never rewrites anything: it reports spans and reasons.

_APOS = "'’"  # noqa: RUF001 - a straight and a curly apostrophe
_CAPITAL = re.compile(rf"[A-Z][\w{_APOS}-]*")
_CAPS = re.compile(r"\b[A-Z][A-Z0-9-]{2,}\b")  # a run of capitals: 'SOLSTICE', 'MV-7'
_CODE = re.compile(r"\b[\w-]*\d[\w:./-]*")  # anything with a digit in it: '314', '2:45', 'C-17'
# after these (or at the start) a capital starts a sentence or a quote: the stops, quotes, brackets and dashes
_OPENS = ".!?:;\"“”‘'([—–-"  # noqa: RUF001 - deliberate quotes and dashes
_HONORIFIC = re.compile(r"\b(?:Mr|Mrs|Ms|Dr|St|Capt|Col|Lt|Sgt|Prof|Fr)\.$")
_I_FORM = re.compile(
    rf"^I[{_APOS}](?:m|d|ll|ve|s)$"
)  # "I'm", "I'd": capitalised, and no name (EXP-096)
_SHORT_ENTITY = 4  # registry names shorter than this (letters) are too common to count


def distinctive(text: str, *, initial: bool = False) -> set[str]:
    """The tokens of ``text`` that name or identify something, lower-cased: capitalised words that do not start a
    sentence or a quote (``initial``: those too), a possessive cut off; runs of capitals; numbers and codes."""
    text = unicodedata.normalize("NFKC", text)
    out = set()
    for m in _CAPITAL.finditer(text):
        before = text[: m.start()].rstrip()
        opens = not before or (before[-1] in _OPENS and not _HONORIFIC.search(before))
        if (initial or not opens) and any(c.islower() for c in m.group()):
            out.add(re.sub(rf"[{_APOS}]s$", "", m.group()))
    out |= set(_CAPS.findall(text))
    out |= {t.strip(".:/-") for t in _CODE.findall(text)}
    return {
        t.lower()
        for t in out
        if t.strip(f".:/-{_APOS}") and t.lower() not in _TITLES and not _I_FORM.match(t)
    }


def _entity_names(game: GameState) -> list[str]:
    """The registry's names and aliases (TASK-035) and the cast's names, each without a leading article."""
    from .ids import cast  # noqa: PLC0415 - ids imports this module

    names = []
    for raw in [x for e in game.entities for x in (e.name, *e.aliases)] + [
        c.name for c in cast(game)
    ]:
        n = re.sub(r"^(?:the|a|an)\s+", "", raw.strip(), flags=re.IGNORECASE).lower()
        if len(re.sub(r"\W", "", n)) >= _SHORT_ENTITY and n not in names:
            names.append(n)
    return names


# a long game has more names and words than ``re``'s own cache of patterns holds (TASK-081)
@functools.lru_cache(maxsize=8192)
def phrase(name: str) -> re.Pattern[str]:
    return re.compile(rf"(?<!\w){re.escape(name)}(?!\w)", re.IGNORECASE)


# the only characters ``re.IGNORECASE`` matches with an ASCII letter besides its two cases, and the only one whose lower
# case is two characters ('İ'): folded to the letter, a text keeps its length and every place a name may match
_ASCII_FOLD = str.maketrans({"İ": "i", "ı": "i", "ſ": "s", "K": "k"})  # noqa: RUF001 - deliberate look-alikes
_NOT_ASCII = re.compile(r"[^\x00-\x7f]+")


@functools.lru_cache(maxsize=16)
def _named_in(text: str, names: tuple[str, ...]) -> frozenset[str]:
    """The ``names`` that ``phrase`` finds in ``text``, worked out with fewer searches of it. TASK-081: a search of a
    long game's whole known text (276k characters at turn 290) for each of the registry's names held the event loop
    for seconds at a time. A name is first looked for in a folded copy of the text, and ``phrase`` is tried only where
    it may match; a name with other characters, only if its longest ASCII run is there. The result is the same, and
    kept for the next guard of the same viewer (consolidation checks each memory of a character with what it knows)."""
    folded = text.translate(_ASCII_FOLD).lower()
    out = set()
    for name in names:
        if not name.isascii():
            # a match holds the name's longest ASCII run too, where the folded text has it in lower case
            run = max(_NOT_ASCII.split(name), key=len).lower()
            if (not run or run in folded) and phrase(name).search(text):
                out.add(name)
            continue
        low = name.lower()
        at = folded.find(low)
        while at >= 0:
            if phrase(name).match(text, at):
                out.add(name)
                break
            at = folded.find(low, at + 1)
    return frozenset(out)


_DISTINCTIVE: dict[
    str, set[str]
] = {}  # an event's description: its ``distinctive`` tokens (never changed in place)
_DISTINCTIVE_KEPT = 50_000


def _event_tokens(description: str) -> set[str]:
    """``distinctive(description)``, kept: the guards of one turn ask for the same events' tokens (TASK-081)."""
    found = _DISTINCTIVE.get(description)
    if found is None:
        if len(_DISTINCTIVE) >= _DISTINCTIVE_KEPT:
            _DISTINCTIVE.clear()
        found = _DISTINCTIVE[description] = distinctive(description)
    return found


# a word spelled out letter by letter, as a board or a code spells it: 'W-A-T-E-R', 'K, A, E, L', 'S. A. L. T'
_SPELLED = re.compile(r"\b[a-z](?:[\s,.\-]+[a-z]\b)+")


def tokens(text: str) -> set[str]:
    """Every word and code of ``text``, lower-cased (what a viewer's text is searched with), each also without a
    possessive and in its hyphenated parts, and the words it spells out letter by letter (EXP-096: a board's 'W-A-T-E-R'
    is the memory's 'WATER'). Compatibility forms are folded ('O₂' is 'O2')."""
    low = unicodedata.normalize("NFKC", text).lower()
    words = set(re.findall(rf"[\w{_APOS}-]+", low))
    words |= {re.sub(rf"[{_APOS}]s$", "", w) for w in words} | {
        re.sub(rf"[{_APOS}]", "", w) for w in words
    }
    words |= {p for w in words for p in w.split("-") if p}
    words |= {re.sub(r"[^a-z]", "", m.group()) for m in _SPELLED.finditer(low)}
    return words | {t.strip(".:/-") for t in _CODE.findall(low)} | _numbers(low)


_UNITS = [
    "zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve",
    "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen",
]  # fmt: skip
_TENS = ["twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]
_NUM = {w: i for i, w in enumerate(_UNITS)} | {w: 10 * i for i, w in enumerate(_TENS, 2)}
_SCALES = {"hundred": 100, "thousand": 1000}
_NUM_WORD = "|".join(sorted([*_NUM, *_SCALES], key=len, reverse=True))
_NUMBER = re.compile(rf"\b(?:{_NUM_WORD})\b(?:[\s-]+(?:and\s+)?(?:{_NUM_WORD})\b)*")


def _numbers(low: str) -> set[str]:
    """The numbers ``low`` writes in words, as digits (EXP-096: the event's 'ninety-four' is the memory's '94').
    'forty-five and forty-seven' is two numbers, 'one hundred and twelve' one."""
    out = set()
    for m in _NUMBER.finditer(low):
        total = cur = 0
        last = ""
        for w in re.findall(rf"\b(?:{_NUM_WORD})\b", m.group()):
            if w == "hundred":
                cur, last = (cur or 1) * _SCALES[w], "scale"
            elif w in _SCALES:
                total, cur, last = total + (cur or 1) * _SCALES[w], 0, "scale"
            else:
                kind = "tens" if w in _TENS else "unit"
                if last == "unit" or (last == "tens" and kind == "tens"):
                    out.add(str(total + cur))
                    total = cur = 0
                cur, last = cur + _NUM[w], kind
        out.add(str(total + cur))
    return out


def viewer_text(game: GameState, viewer: str) -> str:
    """Everything ``viewer`` may know, as one text: the events it knows, its card's record (or the player's
    profile), and what it perceived of the transcript."""
    ids = set(game.knowledge.get(viewer, []))
    parts = [e.description for e in game.ledger if e.id in ids]
    if viewer == PLAYER_ID:
        parts.append(game.player.model_dump_json())
    else:
        from .ids import cast  # noqa: PLC0415 - ids imports this module

        parts += [c.model_dump_json() for c in cast(game) if c.id == viewer]
    parts += [
        seen_by(e, viewer)
        for e in game.transcript
        if witnessed(e, viewer) and e.kind != EntryKind.STEP
    ]
    return "\n".join(parts)


class Leak(NamedTuple):
    span: str  # as it appears in the text
    reason: str


class Guard:
    """The leak guard of one viewer, for checking several of its texts in a row (``leaks``). What does not depend on
    the text checked (the tokens of what the viewer knows, the events it does not know and their tokens, the names its
    text never has) is worked out once, on first need. TASK-081: worked out again for each of an actor's held facts,
    it held the server's event loop for about a minute a turn by turn 270 of a long game (EXP-105.F4). The game must
    not change while a guard is in use."""

    def __init__(
        self,
        game: GameState,
        viewer: str,
        known_text: str | None = None,
        known_tokens: set[str] | None = None,
    ) -> None:
        self.game = game
        self.knows = known_text if known_text is not None else viewer_text(game, viewer)
        ids = set(game.knowledge.get(viewer, []))
        self.hidden = [e for e in game.ledger if e.id not in ids]
        self._known_tokens = known_tokens  # ``tokens(knows)``, when the caller has it
        self._names: list[re.Pattern[str]] | None = None  # the registry's names ``knows`` never has
        self._named: dict[
            int, list[EventRecord]
        ] = {}  # by index in _names: the hidden events with the name
        self._tokens: list[set[str]] = []  # by index in hidden: the event's distinctive tokens
        self._index: dict[
            str, list[int]
        ] = {}  # a token: the indexes of the hidden events that have it

    def _setup(self) -> None:
        if self._known_tokens is None:
            self._known_tokens = tokens(self.knows)
        names = tuple(_entity_names(self.game))
        known = _named_in(self.knows, names)
        self._names = [phrase(name) for name in names if name not in known]
        self._tokens = [_event_tokens(e.description) for e in self.hidden]
        for i, toks in enumerate(self._tokens):
            for tok in toks:
                self._index.setdefault(tok, []).append(i)

    def leaks(self, text: str) -> list[Leak]:
        """``leaks`` of ``text``, for this guard's viewer."""
        if not self.hidden or not text.strip():
            return []
        if self._names is None:
            self._setup()
        names, known_tokens = self._names or [], self._known_tokens or set()
        out: list[Leak] = []
        seen: set[str] = set()

        def report(span: str, where: list[EventRecord]) -> None:
            if span.lower() in seen:
                return
            seen.add(span.lower())
            out.append(
                Leak(
                    span,
                    f"only in events the character does not know ({', '.join(e.id for e in where[:3])})",
                )
            )

        for n, pattern in enumerate(names):
            if m := pattern.search(text):
                if n not in self._named:
                    self._named[n] = [e for e in self.hidden if pattern.search(e.description)]
                if self._named[n]:
                    report(m.group(), self._named[n])
        mine = distinctive(text, initial=True) - known_tokens
        if mine:
            found: dict[str, list[EventRecord]] = {}
            # the hidden events in their order, as if each were searched; those with none of the tokens add nothing
            for i in sorted({i for tok in mine for i in self._index.get(tok, ())}):
                for tok in self._tokens[i] & mine:
                    found.setdefault(tok, []).append(self.hidden[i])
            for tok, where in found.items():
                m = phrase(tok).search(text)
                report(m.group() if m else tok, where)
        return out


def leaks(game: GameState, viewer: str, text: str, known_text: str | None = None) -> list[Leak]:
    """The spans of ``text`` that ``viewer`` cannot know: a registry name or alias, a capitalised name, a number or a
    code that occurs in events of the game ``viewer`` does not know, and nowhere in what it knows (``viewer_text``;
    ``known_text`` passes it in). Several texts of one viewer in a row are checked with one ``Guard``."""
    return Guard(game, viewer, known_text).leaks(text)
