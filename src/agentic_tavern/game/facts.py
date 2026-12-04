"""The fact store (TASK-056, RES-006 §5.2 and §6): what is true now, who holds which version of it, and since when.

The record lane's chronicler reads the accepted events of one span of play (a turn, or with ``[facts] cadence =
"scene"`` a closed scene), as the ledger holds them after the turn: nothing the adjudicator rejected and nothing the
continuity review struck reaches it (TASK-026, TASK-060). The request numbers the entities and the events, and gives
the facts now held about those entities; the model answers with numbers and labels only (EXP-091's prompt v3, 0.892
judged precision on DeepSeek Flash per turn, EXP-091.F3).

Code decides the rest (RES-006 rule 3). Numbers are mapped to ids and checked, and what does not hold is refused and
shown to one retry (rule 4); a fact still refused is logged with the reason. A new established fact on a
single-valued predicate closes the open one with the same subject and predicate; an ``ends`` fact closes the open ones
it names. Who holds a fact is never written by a model: it is whoever knows its establishing event
(``game.knowledge``), so a character who missed the event that replaced it still holds the old version. A claim is
held as a claim, with its speaker, by those who heard it. What the player's character says of their own (themselves,
their past, family, home and belongings) is established even when said in passing; their guess or report about anyone
else, the people of their past included, is their claim; an undertaking given in passing is a promise, with its condition (TASK-073).

A fact can end with no event that says so: a plan carried out, a deadline passed, a thing seen back with its owner
(EXP-100.F4). With ``[facts] close = "scene"`` (TASK-072), when a scene closes one more call lists the open facts
about its people, places and things that can end and asks which its events show ended; an ending of the kinds that
call often gets wrong (``CHECKED``) is put to a second call, which asks of each such fact only whether it still
stands at the scene's end, and is closed only if that call says it does not. Code checks each answer and closes
exactly the fact named, with an ``ends`` fact on the event that shows it, so a holder who missed that event keeps
its version. An end the chronicler gives per turn on a multi-valued predicate closes only the fact its value names.

The store changes no prompt of the turn; the views (``facts_now``, ``held_facts``, ``outdated_holders``) are for the
side panel and for the later readers of held facts (RES-006 §6).
"""

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from pydantic import Field

from agentic_tavern.models import PLAYER_ID, BaseModel

from . import budget as B
from . import entities as E
from . import prompts as P
from .enums import EntityKind, EventSource, StepKind
from .ids import resolve_one
from .llm_schemas import ChronicleFact, ChronicleFacts, ClosedFact, ClosedFacts, FactChecks
from .state import EventRecord, FactRecord, RefusedFact
from .steps import ChronicleStep, EndedFact
from .transcript import step

if TYPE_CHECKING:
    from collections.abc import Callable

    from .context import TurnContext
    from .state import GameState


# --- the closed predicate list (EXP-091 stage 0, accepted by Tomas 2026-11-29) -------------------------------------


@dataclass(frozen=True)
class Predicate:
    name: str
    # single: a new established fact replaces the open one; multi: they add up
    arity: Literal["single", "multi"]
    subject: str  # the argument kinds: person, place, thing, faction, any ('|' for either)
    object: str  # '' when it takes none; a trailing '?' when it may
    value: str
    gloss: str


PREDICATES: dict[str, Predicate] = {
    p.name: p
    for p in (
        Predicate("name", "single", "any", "", "the name", "what the subject is called (a name revealed, given or changed)"),
        Predicate("alias", "multi", "any", "", "another name or title", "a cover name, nickname or title the subject goes by"),
        Predicate("is_a", "multi", "any", "", "role, trade or kind", "what the subject is: a trade, a role, a kind of thing ('a cartographer', 'a transmitter')"),
        Predicate("from", "single", "person", "place?", "where", "where someone comes from or grew up"),
        Predicate("history", "multi", "any", "", "what happened, before or offstage", "a past event told or shown, not played on stage ('trained as a dancer in Leningrad, dismissed at nineteen')"),
        Predicate("related_to", "multi", "person", "person", "the relation word", "kin or partner ('sister', 'husband')"),
        Predicate("works_for", "single", "person", "person|faction", "as what", "employer, master or handler"),
        Predicate("member_of", "multi", "person", "faction", "", "belongs to a group or organisation"),
        Predicate("status", "single", "person", "", "alive | dead | missing | captive | free | injured | other words", "the condition someone is in, offscreen or on"),
        Predicate("ability", "multi", "any", "", "what it can or cannot do", "a capability or a limit ('understands English', 'cannot pass the boundary wall')"),
        Predicate("goal", "multi", "person", "", "what they mean to do or get", "an aim the subject states or shows ('means to find her mentor')"),
        Predicate("owes", "multi", "person", "person", "what is owed", "a debt of money or a favour"),
        Predicate("promised", "multi", "person", "person", "what was promised", "an undertaking given; ends when kept, broken or released"),
        Predicate("agreed", "multi", "person", "person", "the terms", "a deal, contract or clause both sides accepted"),
        Predicate("held_by", "single", "thing", "person", "", "who has the thing on them or in hand"),
        Predicate("owned_by", "single", "thing|place", "person|faction", "", "whose it is, whoever holds it"),
        Predicate("located_at", "single", "thing|person", "place", "where in it", "where a thing is left or hidden, or where someone offstage is; not for who is in the scene"),
        Predicate("state", "single", "thing|place", "", "its condition", "a lasting condition ('sealed', 'broken', 'switched off'), not a passing pose"),
        Predicate("value", "single", "thing", "", "a price or amount", "what something costs or is worth, a quantity or reading ('₩120,000', 'seven coppers')"),
        Predicate("due", "single", "any", "", "when", "a deadline or set time ('the answer by eleven tonight')"),
        Predicate("rule", "multi", "person|place|faction", "", "the rule", "a standing rule, condition or law ('no fae dealings under his roof')"),
        Predicate("looks", "multi", "any", "", "what it looks like", "a lasting description ('soft-spoken, hat and gloves on indoors')"),
        Predicate("other", "multi", "any", "any?", "the fact", "a lasting fact no entry fits; never supersedes anything"),
    )
}  # fmt: skip


def supersedes(p: Predicate) -> bool:
    return p.arity == "single" and p.name != "other"


# --- the prompt (EXP-091 prompt v3; its JSON line is the client's schema hint here) -----------------------------------

SYSTEM = """You keep the record of facts for an interactive story. You read the events of one stretch of play and \
write down the lasting facts they establish: things that will still be true, or still matter, in a later scene.

Leave out gestures, poses, movements within the scene, tones of voice and passing remarks. Leave out what the \
entities' notes already say, and facts already recorded (listed before the events): write one again only when an \
event changes it. Write each fact once. Write a fact only if an event says it; never guess or add detail.

What the player's character says of their own is never a passing remark: themselves, their past, their family, their \
home and their belongings, and a deal or debt of their own. Write it down even when it is said in passing. Nor is an undertaking: what any character, the player's included, says they \
will do or see to themselves is promised, even in passing or in the middle of a longer speech ("I'll tell him \
myself", "that one is mine to sort out"), with its condition in value ("only if a member asks first"). Terms the \
other side accepts are agreed.

Each fact uses one predicate from the list, a subject and, where the predicate has one, an object, both given by \
their number in the entity list. Things with similar names are different entities: use the one the event names. In \
promised, owes and agreed, the subject is the one who gives the promise or owes the debt. If the subject is not in \
the list, give its name in subject_new instead. Put the detail in value: names, numbers, sums, codes and times \
exactly as the event has them.

kind: "established" when the narration or a GM event shows it, when a reveal event states it (a reveal is a true \
secret told), or when the player's character says something of their own (above). What the player's character \
thinks or reports of anyone else is a "claim" with the player's character as speaker, unless the narration or a \
reveal confirms it: a guess, an opinion or a report about another person, the people of their own past included \
(who that person was to them, what they did, what they are like: "he drove for my father and was always a \
coward"), about what someone is doing or wants, or about how things stand now. So is whatever an event says the \
player's character "claims". Whatever any other character says (about themselves, their past or habits, other people or the world) is a "claim" with that speaker, unless the \
narration or a reveal confirms it. A claim gives the speaker's number. "claim" is a kind, never a predicate.

ends: true when an event shows that an earlier fact (from the facts already recorded, or one of yours) stops being \
true: a debt paid, a promise kept or broken, a deal called off, a thing no longer held. Give the same subject, \
predicate and object as that fact.

event: the number of the earliest event that says it.

Predicates (single: a new one replaces the old; multi: they add up):
{predicates}

An empty list is a good answer when nothing lasting happened."""


def predicate_list() -> str:
    rows = []
    for p in PREDICATES.values():
        obj = f" -> {p.object}" if p.object else ""
        rows.append(f"- {p.name} ({p.arity}; {p.subject}{obj}): {p.gloss}")
    return "\n".join(rows)


def system_prompt() -> str:
    return SYSTEM.format(predicates=predicate_list())


# --- a span of play -----------------------------------------------------------------------------------------------


@dataclass
class Unit:
    """The accepted events of one turn ('t12') or one closed scene ('s3'), in ledger order (seed events are none); or
    the seed events of the card's opening ('o0') or of one promoted character's backstory ('b:<cid>') (TASK-062)."""

    key: str
    events: list[EventRecord]

    @property
    def start_turn(self) -> int:
        return min(e.turn for e in self.events)

    @property
    def end_turn(self) -> int:
        return max(e.turn for e in self.events)


def turn_unit(game: GameState, turn: int) -> Unit:
    return Unit(
        f"t{turn}", [e for e in game.ledger if e.turn == turn and e.source != EventSource.SEED]
    )


def scene_unit(game: GameState, scene: int) -> Unit:
    return Unit(
        f"s{scene}", [e for e in game.ledger if e.scene == scene and e.source != EventSource.SEED]
    )


OPENING = "o0"
_BACKSTORY = re.compile(r"^(?P<cid>.+)\.b\d+'*$")  # ``promote.add_backstory``'s ids: <cid>.b<i>


def backstory_of(e: EventRecord) -> str:
    """The promoted character whose backstory this seed event is ('' for one of the card's)."""
    m = _BACKSTORY.match(e.id) if e.source == EventSource.SEED else None
    return m["cid"] if m else ""


def seed_unit(game: GameState) -> Unit:
    """The card's seed events, copied into the ledger at the opening (``story.apply_base``)."""
    return Unit(
        OPENING, [e for e in game.ledger if e.source == EventSource.SEED and not backstory_of(e)]
    )


def backstory_unit(game: GameState, cid: str) -> Unit:
    """The seed events a promotion added for ``cid`` (``promote.add_backstory``)."""
    return Unit(f"b:{cid}", [e for e in game.ledger if backstory_of(e) == cid])


def promoted(game: GameState) -> list[str]:
    """The promoted characters that have backstory events, in ledger order."""
    return list(dict.fromkeys(c for e in game.ledger if (c := backstory_of(e))))


def is_seed(unit: Unit) -> bool:
    return unit.key == OPENING or unit.key.startswith("b:")


def unit_for(game: GameState, key: str) -> Unit:
    """The unit a ``facts_due`` key names."""
    if key == OPENING:
        return seed_unit(game)
    if key.startswith("b:"):
        return backstory_unit(game, key[2:])
    return scene_unit(game, int(key[1:])) if key[0] == "s" else turn_unit(game, int(key[1:]))


def span(game: GameState, unit: Unit) -> str:
    """The unit as the step's title and the call's label name it (stable for the replay cassette)."""
    if unit.key == OPENING:
        return "the card's backstory"
    if unit.key.startswith("b:"):
        return f"{P.name_of(game, unit.key[2:])}'s backstory"
    return f"scene {int(unit.key[1:]) + 1}" if unit.key[0] == "s" else f"turn {unit.key[1:]}"


@dataclass
class Ref:
    id: str
    kind: str  # person, place, thing, faction
    name: str
    note: str


def people(game: GameState) -> list[Ref]:
    """The player, the card's characters and the people introduced in play, with the ids the ledger uses."""
    out = [Ref(PLAYER_ID, "person", game.player.name, "the player's character")]
    out += [Ref(c.id, "person", c.name or c.id, c.summary[:120]) for c in game.base.characters]
    seen = {r.id for r in out}
    out += [Ref(c.id, "person", c.name, c.summary[:120]) for c in game.extras if c.id not in seen]
    return out


_KIND = {EntityKind.ITEM: "thing", EntityKind.PLACE: "place", EntityKind.FACTION: "faction"}


def entities(game: GameState, unit: Unit) -> list[Ref]:
    """People, every place and faction, and the things in play during the unit, as the registry stands now (the lane
    runs right after the unit's last turn, so never a name a thing took later). For a seed unit, the things the
    registry has at the call that are not gone: its events are dated turn 0, not when they are read."""
    merged = set(game.entity_merges)
    out = people(game)
    for e in game.entities:
        if e.id in merged or e.kind not in _KIND:
            continue
        if e.kind == EntityKind.ITEM and (
            bool(e.gone)
            if is_seed(unit)
            else not (e.first_turn <= unit.end_turn and e.last_turn >= unit.start_turn)
        ):
            continue
        out.append(Ref(e.id, _KIND[e.kind], e.name, e.description[:100]))
    return out


def open_facts(game: GameState) -> list[FactRecord]:
    return [f for f in game.facts if f.valid_to is None and f.kind != "ends"]


# TASK-076: the chronicler's "Facts already recorded about them" keeps the open facts it lists within this many tokens,
# the unit's own first. On TASK-072's stores the whole list took 1.8k to 3k tokens at turn 40 and grew by 34 to 98 a
# turn (EXP-104.F4); at 2000, 2 of the 51 ends the recorded answers gave were of a fact the list would leave out
CHRONICLER_FACTS_TOKENS = 2000
RARE_SHARE = 0.03  # a word in at most this share of the open facts' lines is rare enough to tie a fact to the unit


def unit_entities(game: GameState, unit: Unit) -> tuple[set[str], set[str]]:
    """(the ids the unit is about, and those of them it is most about). About: the player, who acts in or witnesses
    its events, where they happen, the things in play during it (``scene_entities``), and whoever and whatever an
    event names. Most: who acts in its events and whoever and whatever an event names, but the player, who acts in
    nearly every turn."""
    first: set[str] = set()
    for e in unit.events:
        first |= {*e.actor_ids, *E.named_in(game, e.description)}
    first -= {"", PLAYER_ID}
    return scene_entities(game, unit) | first, first


def held_about(game: GameState, unit: Unit, listed: set[str]) -> list[tuple[FactRecord, int]]:
    """The open facts about the ``listed`` entities and about a subject the registry does not have, in recording
    order, with each one's rank for the cap: 0, about whom or what the unit is most about; 1, sharing a rare word with
    its events (the events often name a thing more loosely than the registry: "the oven", "the casino"; such a fact
    is listed even when its thing is out of play); 2, about the unit's other entities, the player among them; 3, the
    rest."""
    about, first = unit_entities(game, unit)
    facts = open_facts(game)
    shares = _shares_rare(facts, unit)
    out = []
    for f in facts:
        ids = {f.subject_id, f.object_id}
        if ids & first:
            out.append((f, 0))
        elif shares(f):
            out.append((f, 1))
        elif ids & listed or f.subject_name:
            out.append((f, 2 if ids & about else 3))
    return out


def _shares_rare(facts: list[FactRecord], unit: Unit) -> Callable[[FactRecord], bool]:
    """Whether a fact of ``facts`` shares a rare word with the unit's events: one in at most ``RARE_SHARE`` of the
    facts' lines."""
    words = {id(f): _words(f.text or f.value) for f in facts}
    df: dict[str, int] = {}
    for ws in words.values():
        for w in ws:
            df[w] = df.get(w, 0) + 1
    rare = max(2, int(len(facts) * RARE_SHARE))
    said = _words(" ".join(e.description for e in unit.events))
    return lambda f: any(df.get(w, 0) <= rare for w in words.get(id(f), set()) & said)


def _fact_turn(f: FactRecord) -> tuple[int, int]:
    """A fact id's turn and number (``F12.3``), for newest first."""
    turn, _, n = f.id.removeprefix("F").partition(".")
    return (int(turn) if turn.isdigit() else 0, int(n) if n.isdigit() else 0)


def within(
    rows: list[tuple[FactRecord, int, str]], ceiling: int | None = None
) -> list[tuple[FactRecord, int, str]]:
    """Of (fact, rank, line) in recording order, those that fit ``ceiling`` tokens: best rank first, newest first
    among equals, put back in recording order."""
    order = sorted(
        range(len(rows)), key=lambda i: (rows[i][1], tuple(-n for n in _fact_turn(rows[i][0])))
    )
    ceiling = CHRONICLER_FACTS_TOKENS if ceiling is None else ceiling
    kept, total = set(), 0
    for i in order:
        size = B.tokens(rows[i][2]) + 1
        if total + size <= ceiling:
            kept.add(i)
            total += size
    return [x for i, x in enumerate(rows) if i in kept]


@dataclass
class Request:
    unit: Unit
    refs: list[Ref]  # numbered from 1
    system: str
    user: str
    close: bool = (
        False  # TASK-072: an end on a multi-valued predicate closes only the fact its value names
    )


def build(game: GameState, unit: Unit, *, close: bool = False) -> Request:
    """The request for ``unit``; ``close`` (TASK-072): an end the answer gives on a multi-valued predicate closes
    only the fact its value names (the request is the same)."""
    refs = entities(game, unit)
    num = {r.id: i for i, r in enumerate(refs, 1)}
    lines = ["Entities:"]
    lines += [
        f"{i}. [{r.kind}] {r.name}" + (f" ({r.note})" if r.note else "")
        for i, r in enumerate(refs, 1)
    ]
    held = held_about(game, unit, set(num))
    if held:
        names = {e.id: e.name for e in game.entities}

        def ref(
            i: str,
        ) -> str:  # an entity not in the list (a thing not seen in the unit) is named, not numbered
            return str(num[i]) if i in num else f'"{names.get(i, i)}"'

        rows = []
        for f, rank in held:
            subj = ref(f.subject_id) if f.subject_id else f'"{f.subject_name or "?"}"'
            obj = f" -> {ref(f.object_id)}" if f.object_id else ""
            rows.append((f, rank, f"- {subj} {f.predicate}{obj}: {f.value}"))
        kept = within(rows)
        lines += ["", "Facts already recorded about them:", *(line for _, _, line in kept)]
        if len(kept) < len(rows):
            lines.append(f"(and {len(rows) - len(kept)} more, older or about others, not listed)")
    if is_seed(unit):
        lines += ["", "Events (the story's background, before play):"]
    else:
        kind = "scene" if unit.key[0] == "s" else "turn"
        lines += [
            "",
            f"Events ({kind} {unit.key[1:]}, turns {unit.start_turn} to {unit.end_turn}):",
        ]
    lines += _event_lines(unit.events, {r.id: r.name for r in refs})
    return Request(unit=unit, refs=refs, system=system_prompt(), user="\n".join(lines), close=close)


def _event_lines(events: list[EventRecord], names: dict[str, str]) -> list[str]:
    out = []
    for i, e in enumerate(events, 1):
        who = ", ".join(names.get(a, a) for a in e.actor_ids)
        out.append(
            f"{i}. [turn {e.turn}, {e.source}{', by ' + who if who else ''}] {e.description}"
        )
    return out


# --- code decides -------------------------------------------------------------------------------------------------


def _key(f: FactRecord) -> tuple[str, str]:
    return (f.subject_id or f.subject_name.lower(), f.predicate)


def _name(game: GameState, req: Request, eid: str) -> str:
    return next((r.name for r in req.refs if r.id == eid), None) or next(
        (e.name for e in game.entities if e.id == eid), eid
    )


def _text(game: GameState, req: Request, f: FactRecord) -> str:
    subj = _name(game, req, f.subject_id) if f.subject_id else f.subject_name
    obj = f" {_name(game, req, f.object_id)}" if f.object_id else ""
    end = "no longer: " if f.kind == "ends" else ""
    return f"{end}{subj} {f.predicate}{obj}" + (f": {f.value}" if f.value else "")


def _named(game: GameState, name: str) -> str:
    """The id of the one person, place, thing or faction ``name`` names exactly (a thing out of play in the span is
    not numbered, and the request names it in quotes); '' if none does, or more than one."""
    if cid := resolve_one(game, name):
        return cid
    k = E.key(name)
    hits = {
        e.id for e in game.entities if e.id not in game.entity_merges and k and k in E.keys_of(e)
    }
    return hits.pop() if len(hits) == 1 else ""


def _subject(game: GameState, req: Request, raw: ChronicleFact) -> tuple[str, str]:
    """(the subject's id, its name when the registry has no such entity)."""
    if raw.subject is not None:
        return req.refs[raw.subject - 1].id, ""
    name = raw.subject_new.strip()
    return (cid, "") if (cid := _named(game, name)) else ("", name)


def _refusal(game: GameState, req: Request, raw: ChronicleFact) -> str:
    """Why a fact of the answer cannot be stored ('' when it can), against the log as it stands."""
    n = len(req.refs)
    p = PREDICATES.get(raw.predicate)
    if p is None:
        return f"predicate “{raw.predicate}” is not in the list"
    if not 1 <= raw.event <= len(req.unit.events):
        return f"event {raw.event} is not in the list"
    if raw.subject is None and not raw.subject_new.strip():
        return "no subject"
    if raw.subject is not None and not 1 <= raw.subject <= n:
        return f"subject {raw.subject} is not in the entity list"
    if raw.object is not None and not 1 <= raw.object <= n:
        return f"object {raw.object} is not in the entity list"
    if raw.kind == "claim" and not (raw.speaker is not None and 1 <= raw.speaker <= n):
        return "a claim without a speaker from the entity list"
    if raw.ends:
        subj, name = _subject(game, req, raw)
        obj = req.refs[raw.object - 1].id if raw.object is not None else ""
        found = _ended(game, req, (subj or name.lower(), p.name), obj, raw.value)
        if found == []:
            return "ends: no fact recorded with that subject, predicate and object is open"
        if found is None:
            return (
                "ends: more than one fact with that subject, predicate and object is open; put the words of the "
                "one that ended in value"
            )
    return ""


_WORD = re.compile(r"[a-z0-9]{4,}")


def _words(text: str) -> set[str]:
    return set(_WORD.findall(text.lower()))


def _ended(
    game: GameState, req: Request, key: tuple[str, str], obj: str, value: str
) -> list[FactRecord] | None:
    """The open facts an end closes. Before TASK-072 (and with ``close`` off): every open fact with its subject,
    predicate and object, so an end on a multi-valued predicate closed them all (23 ends in EXP-100's six games
    closed three or more). With it on, of several open facts the one whose value shares the most words with the
    end's; None when no one does."""
    found = [f for f in open_facts(game) if _key(f) == key and (not obj or f.object_id == obj)]
    if not req.close or len(found) <= 1:
        return found
    words = _words(value)
    scores = [len(words & _words(f.value)) for f in found]
    best = max(scores)
    return [found[scores.index(best)]] if best and scores.count(best) == 1 else None


def _value_words(value: str) -> set[str]:
    return set(E.key(value).split())


def repeats(game: GameState, fact: FactRecord) -> FactRecord | None:
    """TASK-076.3: the open fact ``fact`` only says again: the same subject, predicate, object, kind and speaker, and
    every word of its value already in that fact's (so "forty-one" is news after "forty-five", "cartographer" is not
    after "cartographer"). The chronicler's list is capped, so it may not see an old fact it would write again."""
    words = _value_words(fact.value)
    for f in open_facts(game):
        if (_key(f), f.object_id, f.kind, f.speaker) == (
            _key(fact),
            fact.object_id,
            fact.kind,
            fact.speaker,
        ) and words <= _value_words(f.value):
            return f
    return None


def apply(
    game: GameState,
    req: Request,
    ans: ChronicleFacts,
    repeated: list[str] | None = None,
) -> tuple[list[FactRecord], list[RefusedFact]]:
    """Add the answer's facts to ``game.facts`` in order, closing what they replace or end; returns (the facts added,
    the ones refused). A fact that only repeats an open one (``repeats``) is not added: that fact's id goes to
    ``repeated``."""
    added: list[FactRecord] = []
    refused: list[RefusedFact] = []
    for raw in ans.facts:
        why = _refusal(game, req, raw)
        if why:
            refused.append(
                RefusedFact(turn=game.turn, unit=req.unit.key, raw=raw.model_dump(), reason=why)
            )
            continue
        p = PREDICATES[raw.predicate]
        e = req.unit.events[raw.event - 1]
        subj, name = _subject(game, req, raw)
        kind: Literal["established", "claim", "ends"] = "ends" if raw.ends else raw.kind
        n = 1 + sum(1 for f in game.facts if f.id.startswith(f"F{e.turn}."))
        fact = FactRecord(
            id=f"F{e.turn}.{n}",
            subject_id=subj,
            subject_name=name,
            predicate=p.name,
            object_id=req.refs[raw.object - 1].id if raw.object is not None else "",
            value=raw.value.strip(),
            valid_from=e.turn,
            event_id=e.id,
            kind=kind,
            speaker=req.refs[raw.speaker - 1].id if raw.kind == "claim" and raw.speaker else "",
            provenance="told_by"
            if raw.kind == "claim" or e.source == EventSource.REVEAL
            else "saw",
        )
        fact.text = _text(game, req, fact)
        if fact.kind != "ends" and (old := repeats(game, fact)) is not None:
            if repeated is not None:
                repeated.append(old.id)
            continue
        if fact.kind == "ends":
            fact.valid_to = e.turn
            for f in _ended(game, req, _key(fact), fact.object_id, fact.value) or []:
                f.valid_to, f.closed_by = e.turn, fact.id
        elif fact.kind == "established" and supersedes(p):
            for f in open_facts(game):
                if _key(f) == _key(fact) and f.kind == "established":
                    f.valid_to, f.closed_by = e.turn, fact.id
        game.facts.append(fact)
        added.append(fact)
    return added, refused


def problems(game: GameState, req: Request, ans: ChronicleFacts) -> list[str]:
    """The refusals the answer would meet, for the retry (applied to a copy of the log, in order)."""
    probe = game.model_copy(update={"facts": [f.model_copy() for f in game.facts]})
    _, refused = apply(probe, req, ans)
    return [f"Refused {r.raw}: {r.reason}." for r in refused]


# --- the record lane's call ------------------------------------------------------------------------------------------


def done(game: GameState, unit: Unit) -> bool:
    """The unit's facts are already in the log (a lane cut short and run again does not write them twice)."""
    ids = {e.id for e in unit.events}
    return any(f.event_id in ids for f in game.facts) or any(
        r.unit == unit.key for r in game.refused_facts
    )


def closing(ctx: TurnContext) -> bool:
    """TASK-072: ``[facts] close`` is on (an end closes only the fact its value names)."""
    return ctx.facts.close != "off"


async def chronicle(game: GameState, ctx: TurnContext, unit: Unit) -> None:
    """The facts of one span of play, added to the log. A failed call shows in its step and adds nothing (rule 8)."""
    if not unit.events or done(game, unit):
        return
    label = span(game, unit)
    async with step(game, f"{StepKind.CHRONICLE}:{unit.key}", title=f"Facts · {label}") as st:
        req = build(game, unit, close=closing(ctx))
        data = ChronicleStep(unit=unit.key, events=[e.id for e in unit.events])
        st.data = data.model_dump()
        try:
            ans = await ctx.planner.structured(
                stage="chronicler",
                label=f"facts: {label}",
                system=req.system,
                user=req.user,
                output=ChronicleFacts,
                trace=st.calls,
                temperature=0.2,
                check=lambda a: problems(game, req, a),
                session=game.game_id,
            )
        except Exception as exc:  # recorded in the step, then raised to the lane, which goes on
            data.error = f"{type(exc).__name__}: {exc}"[:500]
            st.data = data.model_dump()
            raise
        data.facts, data.refused = apply(game, req, ans, data.repeated)
        game.refused_facts += data.refused
        st.data = data.model_dump()
        st.summary = (
            f"{label}: {len(data.facts)} fact(s)"
            + (f" · {len(data.refused)} refused" if data.refused else "")
            + (f" · {len(data.repeated)} repeated" if data.repeated else "")
        )
    game.touch()


# --- TASK-072: what the closed scene ended -------------------------------------------------------------------------

# the predicates whose facts can end with no event that says so (EXP-100.F4: 26 of its 32 "over" or "passing" lines
# were on promised, agreed, goal, rule and other)
CAN_END = (
    "promised",
    "agreed",
    "goal",
    "rule",
    "owes",
    "due",
    "held_by",
    "located_at",
    "value",
    "state",
    "status",
    "other",
)

CLOSE_SYSTEM = """You keep the record of facts for an interactive story. A scene has just closed. You are given the \
facts recorded earlier that are still marked as standing, and the events of the scene. Say which of those facts the \
scene's events show have stopped being true.

A fact stops being true when the events show it: a promise kept or broken; a plan, an assignment or a goal carried \
out, reached or given up; a deal or an agreement concluded or called off; a debt paid; a rule or a permission for a \
place or an occasion that is now over, or that someone lifts; a set time or a deadline that has passed; a thing \
given back, handed on, left behind or taken; someone or something gone elsewhere; a state, a condition or a reading \
that changed. A promise, a plan, a rule or a permission that belongs to an occasion (a performance, a meal, a search, \
a watch, a game) or to a place ends when that occasion is over or the place is left, kept or not: its end is "over". \
A goal ends when the events show it reached (the answer given, the thing found) or given up.

Some facts are someone's word ("said by"): close one when the events show that what was said, promised or \
planned is over, the same way. Leave out a fact that still stands, one the events do not touch, and one you are not \
sure of. What has not happened yet still stands: a promise not yet kept, a plan not yet carried out, a booking or a \
time not yet reached. What a thing, a place or a person is, looks like or is known for does not end when it moves, \
changes hands or is left behind; only who has it or where it is ends. Judge a set time or a deadline against the \
time now, which is given. Never guess: an event must show it.

For each fact that stopped being true: fact, its number in the list; event, the number of the earliest event that \
shows it; how it ended. An empty list is a good answer when nothing ended."""


def scene_entities(game: GameState, unit: Unit) -> set[str]:
    """The ids the closed scene touches: the player, who acted in or saw its events, where they happened, and the
    things in play during it."""
    ids = {PLAYER_ID}
    for e in unit.events:
        ids |= {*e.actor_ids, *e.witness_ids}
        if e.place_id:
            ids.add(e.place_id)
    ids |= {
        e.id
        for e in game.entities
        if e.kind == EntityKind.ITEM
        and e.first_turn <= unit.end_turn
        and e.last_turn >= unit.start_turn
    }
    return ids


def can_end(game: GameState, unit: Unit) -> list[FactRecord]:
    """The open facts about the scene's people, places and things whose predicate can end, claims included (a promise
    an NPC made is stored as its claim, EXP-100's l16 and l97)."""
    ids = scene_entities(game, unit)
    return [
        f
        for f in open_facts(game)
        if f.predicate in CAN_END and (f.subject_id in ids or f.object_id in ids or f.subject_name)
    ]


# the endings the closing call often gets wrong (stage 3's blind read at the scene's end: changed, over, moved,
# dropped and passed 15 of 43 wrong; done, kept and broken 2 of 27): each is put to the check call first
CHECKED = frozenset({"changed", "over", "moved", "dropped", "passed"})

CHECK_SYSTEM = """You check the record of facts for an interactive story. A scene has just closed. For each fact \
listed, say from the scene's events whether it still stood at the end of the scene.

stands: true if it was still true or still in force at the end of the scene: a promise not yet kept or broken, a \
plan not yet carried out or dropped, a deal still in force, a thing still with that holder or in that place, a \
state not yet changed, a lasting fact about someone or something. false only if the events show it had stopped \
being true: kept, broken, carried out, given up, called off, a set time passed, the occasion or the place it was \
for over or left, a thing now with someone else or somewhere else, a state or a reading replaced.

A fact that is someone's word ("said by"): judge whether what was said, promised or planned still stood, not whether \
it was true. What the events never mention again still stands, unless the events show that its occasion is over. \
Judge a set time against the time now, which is given. When you are not sure, it stands.

Give one check for each fact in the list."""


@dataclass
class CloseRequest:
    unit: Unit
    facts: list[FactRecord]  # numbered from 1
    system: str
    user: str


def bare(name: str) -> str:
    """A thing's name without the state the scene's list wrote into it ('the photograph, face up on the table' is
    'the photograph'): the registry keeps the two in one name, and a pose that changed read as the fact ending
    (stage 3's wrong closes). A stopgap until the registry keeps them apart."""
    return name.split(", ", 1)[0].strip() or name


def bare_text(game: GameState, f: FactRecord) -> str:
    """The fact as one line, with each thing named without its state (people and places as they are)."""
    things = {e.id: e for e in game.entities}

    def name(i: str) -> str:
        e = things.get(i)
        if e is None:
            return next((r.name for r in people(game) if r.id == i), i)
        return bare(e.name) if e.kind == EntityKind.ITEM else e.name

    subj = name(f.subject_id) if f.subject_id else f.subject_name
    obj = f" {name(f.object_id)}" if f.object_id else ""
    return f"{subj} {f.predicate}{obj}" + (f": {f.value}" if f.value else "")


def close_ranked(
    game: GameState, unit: Unit, asked: list[FactRecord]
) -> list[tuple[FactRecord, int]]:
    """TASK-080: each fact ``can_end`` asks with its rank for the close call's cap. The facts recorded since the scene
    began, or in its last ``CLOSE_RECENT_TURNS`` turns when it was shorter, come first (74 of the 80 facts EXP-105's
    closes ended to turn 216 were the scene's own; its late scenes ran 1 to 5 turns and ended the scene before's),
    then the older ones; within each, as ``held_about`` ranks: about whom or what the scene's events are most about
    (who acts in them, whoever and whatever they name, but the player), then sharing a rare word with the events,
    then the rest (about the scene's other entities)."""
    _, first = unit_entities(game, unit)
    shares = _shares_rare(open_facts(game), unit)
    since = min(unit.start_turn, unit.end_turn - CLOSE_RECENT_TURNS)

    def rank(f: FactRecord) -> int:
        about = 0 if {f.subject_id, f.object_id} & first else 1 if shares(f) else 2
        return about + (0 if f.valid_from >= since else 3)

    return [(f, rank(f)) for f in asked]


# TASK-080: the scene-close call lists the facts ``can_end`` asks within this many tokens, ranked (``close_ranked``),
# newest first among equals; the rest stay standing and come up at a later close. Uncapped, the list was 37k tokens
# at scene 17 of EXP-105's soak (922 facts), the largest prompt of the game (EXP-105.F2)
CLOSE_FACTS_TOKENS = 5000
CLOSE_RECENT_TURNS = (
    20  # the facts of at least this many turns before the close rank first (``close_ranked``)
)


# TASK-085: the terms and clocks still open as a chapter ends, for the next chapter's planning (the arc planner writes
# the chapter summary every later prompt reads, and plans the arc). In EXP-105's game the summary dropped most of the
# set times, deadlines and standing terms of its chapter's end (25 omissions over 7 closes; 10 of the 20 slips in the
# next chapter's plan and opening traced to one, EXP-105.F8), while the store held them
TERMS = frozenset({"due", "promised", "agreed", "rule", "owes"})
OPEN_TERMS_TOKENS = 1500


def open_terms(game: GameState, ceiling: int = OPEN_TERMS_TOKENS) -> list[str]:
    """TASK-085: the open set times, promises, deals, standing rules and debts (``TERMS``; established facts, not
    claims), one line each in recording order, within ``ceiling`` tokens: those recorded in the chapter now ending
    first, then older ones, newest first within each."""
    rows = [
        (f, 0 if f.valid_from >= game.chapter_start_turn else 1, bare_text(game, f))
        for f in open_facts(game)
        if f.predicate in TERMS and f.kind == "established"
    ]
    return [line for _, _, line in within(rows, ceiling)]


def build_close(game: GameState, unit: Unit) -> CloseRequest:
    names = {r.id: r.name for r in people(game)} | {e.id: e.name for e in game.entities}

    def line(f: FactRecord) -> str:
        said = f"said by {names.get(f.speaker, f.speaker)}, " if f.kind == "claim" else ""
        return f"{bare_text(game, f)} ({said}since turn {f.valid_from})"

    rows = [(f, rank, line(f)) for f, rank in close_ranked(game, unit, can_end(game, unit))]
    kept = within(rows, CLOSE_FACTS_TOKENS)
    asked = [f for f, _, _ in kept]
    lines = ["Facts still marked as standing:"]
    lines += [f"{i}. {text}" for i, (_, _, text) in enumerate(kept, 1)]
    if len(kept) < len(rows):
        lines.append(f"(and {len(rows) - len(kept)} more, older or about others, not listed)")
    if game.scene.time:
        lines += ["", f"The time now: {game.scene.time}"]
    lines += [
        "",
        f"Events (scene {int(unit.key[1:]) + 1}, turns {unit.start_turn} to {unit.end_turn}):",
    ]
    lines += _event_lines(unit.events, names)
    return CloseRequest(unit=unit, facts=asked, system=CLOSE_SYSTEM, user="\n".join(lines))


def _close_refusal(game: GameState, req: CloseRequest, n: int, ev: int, seen: set[int]) -> str:
    if not 1 <= n <= len(req.facts):
        return f"fact {n} is not in the list"
    if not 1 <= ev <= len(req.unit.events):
        return f"event {ev} is not in the list"
    if n in seen:
        return f"fact {n} is given twice"
    f = req.facts[n - 1]
    if f.valid_to is not None:
        return f"fact {n} is no longer open"
    order = {e.id: i for i, e in enumerate(game.ledger)}
    if order.get(req.unit.events[ev - 1].id, -1) <= order.get(f.event_id, -1):
        return f"event {ev} is not after the event fact {n} was recorded from"
    return ""


def apply_close(
    game: GameState, req: CloseRequest, ans: ClosedFacts
) -> tuple[list[FactRecord], list[EndedFact], list[RefusedFact]]:
    """Close each fact the answer names with an ``ends`` fact on the event that shows it; returns (the ends facts,
    what each closed, the refused)."""
    added: list[FactRecord] = []
    ended: list[EndedFact] = []
    refused: list[RefusedFact] = []
    seen: set[int] = set()
    for raw in ans.closed:
        why = _close_refusal(game, req, raw.fact, raw.event, seen)
        if why:
            refused.append(
                RefusedFact(turn=game.turn, unit=req.unit.key, raw=raw.model_dump(), reason=why)
            )
            continue
        seen.add(raw.fact)
        old = req.facts[raw.fact - 1]
        e = req.unit.events[raw.event - 1]
        n = 1 + sum(1 for f in game.facts if f.id.startswith(f"F{e.turn}."))
        end = old.model_copy(
            update={
                "id": f"F{e.turn}.{n}",
                "text": f"no longer: {old.text}",
                "valid_from": e.turn,
                "valid_to": e.turn,
                "closed_by": "",
                "event_id": e.id,
                "kind": "ends",
                "speaker": "",
                "provenance": "saw",
            }
        )
        old.valid_to, old.closed_by = e.turn, end.id
        game.facts.append(end)
        added.append(end)
        ended.append(EndedFact(fact=old.id, event=e.id, how=raw.how))
    return added, ended, refused


def close_problems(game: GameState, req: CloseRequest, ans: ClosedFacts) -> list[str]:
    """The refusals the answer would meet, for the retry (on a copy of the log)."""
    probe = game.model_copy(update={"facts": [f.model_copy() for f in game.facts]})
    copies = {f.id: f for f in probe.facts}
    preq = CloseRequest(req.unit, [copies[f.id] for f in req.facts], req.system, req.user)
    _, _, refused = apply_close(probe, preq, ans)
    return [f"Refused {r.raw}: {r.reason}." for r in refused]


def build_check(game: GameState, req: CloseRequest, items: list[ClosedFact]) -> str:
    """The check call's request: the facts the closing call ended with an ending in ``CHECKED``, numbered anew, the
    time, and the scene's events (the closing call's event and ending are not shown)."""
    names = {r.id: r.name for r in people(game)} | {e.id: e.name for e in game.entities}
    lines = ["Facts:"]
    for i, c in enumerate(items, 1):
        f = req.facts[c.fact - 1]
        said = f"said by {names.get(f.speaker, f.speaker)}, " if f.kind == "claim" else ""
        lines.append(f"{i}. {bare_text(game, f)} ({said}since turn {f.valid_from})")
    if game.scene.time:
        lines += ["", f"The time now: {game.scene.time}"]
    unit = req.unit
    lines += [
        "",
        f"Events (scene {int(unit.key[1:]) + 1}, turns {unit.start_turn} to {unit.end_turn}):",
    ]
    lines += _event_lines(unit.events, names)
    return "\n".join(lines)


def to_check(req: CloseRequest, ans: ClosedFacts) -> list[ClosedFact]:
    """The closing call's ends to put to the check: an ending in ``CHECKED``, on a fact of the list, once each."""
    seen: set[int] = set()
    out = []
    for c in ans.closed:
        if c.how in CHECKED and 1 <= c.fact <= len(req.facts) and c.fact not in seen:
            seen.add(c.fact)
            out.append(c)
    return out


def check_problems(n: int, ans: FactChecks) -> list[str]:
    return [f"fact {c.fact} is not in the list." for c in ans.checks if not 1 <= c.fact <= n]


def confirmed(
    ans: ClosedFacts, items: list[ClosedFact], checks: FactChecks
) -> tuple[ClosedFacts, list[ClosedFact]]:
    """The closing call's answer with the checked ends the check did not confirm taken out; and those taken out. A
    fact the check left out of its answer still stands."""
    ended = {c.fact for c in checks.checks if not c.stands}
    out = [c for i, c in enumerate(items, 1) if i not in ended]
    drop = {id(c) for c in out}
    return ClosedFacts(closed=[c for c in ans.closed if id(c) not in drop]), out


async def close(game: GameState, ctx: TurnContext, scene: int) -> None:
    """At a scene's close (``[facts] close = "scene"``): end the open facts its events show ended. A failed call
    shows in its step and closes nothing; run again, it lists only what is still open."""
    unit = scene_unit(game, scene)
    if not unit.events:
        return
    req = build_close(game, unit)
    if not req.facts:
        return
    label = f"scene {scene + 1}"
    async with step(game, f"{StepKind.CHRONICLE}:c{scene}", title=f"Facts ended · {label}") as st:
        data = ChronicleStep(
            unit=f"c{scene}", events=[e.id for e in unit.events], asked=[f.id for f in req.facts]
        )
        st.data = data.model_dump()
        try:
            ans = await ctx.planner.structured(
                stage="chronicler",
                label=f"facts ended: {label}",
                system=req.system,
                user=req.user,
                output=ClosedFacts,
                trace=st.calls,
                temperature=0.2,
                check=lambda a: close_problems(game, req, a),
                session=game.game_id,
            )
        except Exception as exc:  # recorded in the step, then raised to the lane, which goes on
            data.error = f"{type(exc).__name__}: {exc}"[:500]
            st.data = data.model_dump()
            raise
        if items := to_check(req, ans):
            try:
                checks = await ctx.planner.structured(
                    stage="chronicler",
                    label=f"facts ended, checked: {label}",
                    system=CHECK_SYSTEM,
                    user=build_check(game, req, items),
                    output=FactChecks,
                    trace=st.calls,
                    temperature=0.2,
                    check=lambda a: check_problems(len(items), a),
                    session=game.game_id,
                )
            except Exception as exc:  # noqa: BLE001 - a failed check closes none of the checked ends; the others are
                data.error = f"check: {type(exc).__name__}: {exc}"[:500]
                checks = FactChecks()
            ans, kept = confirmed(ans, items, checks)
            data.unconfirmed = [
                EndedFact(
                    fact=req.facts[c.fact - 1].id, event=req.unit.events[c.event - 1].id, how=c.how
                )
                for c in kept
                if 1 <= c.event <= len(req.unit.events)
            ]
        data.facts, data.ended, data.refused = apply_close(game, req, ans)
        game.refused_facts += data.refused
        st.data = data.model_dump()
        st.summary = (
            f"{label}: {len(data.ended)} of {len(req.facts)} ended"
            + (f" · {len(data.unconfirmed)} not confirmed" if data.unconfirmed else "")
            + (f" · {len(data.refused)} refused" if data.refused else "")
        )
    game.touch()


# --- the views ---------------------------------------------------------------------------------------------------------


def holders(game: GameState, f: FactRecord) -> list[str]:
    """Who holds the fact: whoever knows the event that established it (the player included)."""
    return sorted(cid for cid, ids in game.knowledge.items() if f.event_id in ids)


def _closer(game: GameState, f: FactRecord) -> FactRecord | None:
    return next((x for x in game.facts if x.id == f.closed_by), None) if f.closed_by else None


class FactView(BaseModel):
    fact: FactRecord
    holders: list[str] = Field(default_factory=list)


class HeldFact(BaseModel):
    """A fact as one character holds it: ``current`` (it holds), ``outdated`` (replaced or ended by an event the
    character does not know: it still believes it) or ``past`` (it knows the fact no longer holds)."""

    fact: FactRecord
    status: Literal["current", "outdated", "past"]
    closed_by: FactRecord | None = None


class OutdatedFact(BaseModel):
    """A replaced or ended fact, the fact that closed it, and who still holds the old version (dramatic material for
    the director, RES-006 §6)."""

    fact: FactRecord
    closed_by: FactRecord
    holders: list[str]


def facts_now(game: GameState) -> list[FactView]:
    """What holds now, omnisciently, with who holds each."""
    return [FactView(fact=f, holders=holders(game, f)) for f in open_facts(game)]


def held_facts(game: GameState, cid: str) -> list[HeldFact]:
    """What one character holds: every fact whose event it knows, stale versions included, with provenance."""
    known = set(game.knowledge.get(cid, []))
    out = []
    for f in game.facts:
        if f.kind == "ends" or f.event_id not in known:
            continue
        closer = _closer(game, f)
        status: Literal["current", "outdated", "past"] = (
            "current" if closer is None else "past" if closer.event_id in known else "outdated"
        )
        out.append(HeldFact(fact=f, status=status, closed_by=closer if status == "past" else None))
    return out


def outdated_holders(game: GameState) -> list[OutdatedFact]:
    """Who holds an old version: the holders of each closed fact who do not know the event that closed it."""
    out = []
    for f in game.facts:
        closer = _closer(game, f)
        if f.kind == "ends" or closer is None:
            continue
        stale = [
            c for c in holders(game, f) if closer.event_id not in set(game.knowledge.get(c, []))
        ]
        if stale:
            out.append(OutdatedFact(fact=f, closed_by=closer, holders=stale))
    return out


class GameFacts(BaseModel):
    """The fact store's views for the side panel: what holds now, what each character holds, who holds an old
    version, and what the checks refused."""

    now: list[FactView] = Field(default_factory=list)
    held: dict[str, list[HeldFact]] = Field(default_factory=dict)
    outdated: list[OutdatedFact] = Field(default_factory=list)
    refused: list[RefusedFact] = Field(default_factory=list)


def views(game: GameState) -> GameFacts:
    who = [
        cid
        for cid in game.knowledge
        if any(f.event_id in set(game.knowledge[cid]) for f in game.facts)
    ]
    return GameFacts(
        now=facts_now(game),
        held={cid: held_facts(game, cid) for cid in who},
        outdated=outdated_holders(game),
        refused=list(game.refused_facts),
    )
