"""Held facts in the prompts (TASK-067, RES-006 §6): the fact store read by the actors, the director and the adjudicator.

``[facts] prompts`` lists the roles that read it; a role not listed gets today's prompt, byte for byte.

- **An actor** gets WHAT YOU HOLD: the facts it holds about who and what is here (``here``), less those it knows to
  have ended. An old version reads as a current one (the actor does not know it is old). Each line says where the
  actor has it from (it was there, someone told it, someone said it, it said it) and, when its event was private, that
  it is not common knowledge; the other holders are never named. Each line is checked with the leak guard
  (``knowledge.leaks``) against what the actor knows and left out when flagged.
- **The director and the adjudicator** get FACTS: what holds about who is here (with who knows it when its event was
  private), who still holds an old version, and what was only said, beside the record where it differs.

Each block keeps to its ceiling, the most useful facts first (``rank``). Nothing here writes to the store, the ledger
or a memory; what was shown, cut by the ceiling or left out by the guard goes to the step's data.
"""

import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from agentic_tavern.models import PLAYER_ID

from . import budget as B
from . import entities as E
from . import facts as F
from . import knowledge as K
from . import prompts as P
from .enums import EntityKind, EventScope, EventSource
from .ids import cast
from .steps import FactsShown, LeftOut

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

    from .llm_schemas import ActorProposal, PlayerAction
    from .state import EventRecord, FactRecord, GameState

HELD_FACTS_TOKENS = 600  # an actor's WHAT YOU HOLD (step 0)
FACTS_TOKENS = 1000  # the director's and the adjudicator's FACTS (step 0)
# not in the list of who holds an old version: ``other`` (a fact no entry fits) and ``state``, whose old versions were a
# passing condition or the same state restated in 11 of 12 cases on step 0's stores
OUTDATED_LEFT_OUT = frozenset({"other", "state"})
_DEALS = frozenset({"promised", "owes", "agreed", "due"})
_NAMES = frozenset({"name", "alias"})


@dataclass
class Block:
    """A role's section and what it showed."""

    section: B.Section
    data: FactsShown = field(default_factory=FactsShown)


# --- who and what is here ------------------------------------------------------------------------------------------


def _name_keys(name: str) -> set[str]:
    """A person's full name and its parts long enough to name them ('Katya', 'Orlova'), as ``entities.key`` writes
    them."""
    parts = [
        p
        for p in re.findall(r"[\w'-]+", name)
        if len(p) >= K.MIN_NAME_PART and p.lower() not in K._TITLES  # noqa: SLF001 - the same honorifics
    ]
    return {k for k in (E.key(name), *(E.key(p) for p in parts)) if k}


def named_in(game: GameState, text: str) -> set[str]:
    """The people, things, places and factions ``text`` names, matched as ``entities.listed_places`` matches places."""
    if not text.strip():
        return set()
    k = f" {E.key(text)} "
    out = {
        e.id
        for e in game.entities
        if e.id not in game.entity_merges and any(f" {n} " in k for n in E.keys_of(e) if n)
    }
    people = [(PLAYER_ID, game.player.name), *((c.id, c.name) for c in cast(game))]
    out |= {cid for cid, name in people if name and any(f" {n} " in k for n in _name_keys(name))}
    return out


def here(game: GameState, texts: Iterable[str] = ()) -> set[str]:
    """The entities a turn's facts are about: the people present and the player; the things of the scene's place and
    those carried by someone present; the place and the places it is part of; and whoever and whatever ``texts`` (this
    turn's input as the viewer perceived it, the proposals) name."""
    out = {PLAYER_ID, *game.scene.present_character_ids}
    out |= {i.id for i in game.inventory if i.id}
    place = E.get(game, game.scene.place_id) if game.scene.place_id else None
    if place is not None:
        out |= {place.id, *E._ancestors(game, place.id), *place.thing_ids}  # noqa: SLF001 - the parent chain
    for f in F.open_facts(game):  # a thing held by someone present
        if f.predicate == "held_by" and f.kind == "established" and f.object_id in out:
            out.add(f.subject_id)
    for t in texts:
        out |= named_in(game, t)
    out.discard("")
    return out


# --- one fact as a sentence ----------------------------------------------------------------------------------------


def _verb(subject: str, one: str, many: str) -> str:
    return many if subject == "you" else one


def sentence(f: FactRecord, subj: str, obj: str) -> str:
    """The fact as a sentence, without its predicate's label ('Tobias Wren has the fountain pen')."""
    v = f.value.strip()
    p = f.predicate
    if p == "name":
        return f"{subj} {_verb(subj, 'is', 'are')} called {v}"
    if p == "alias":
        return f"{subj} also {_verb(subj, 'goes', 'go')} by {v}"
    if p == "held_by" and obj:
        return f"{obj} {_verb(obj, 'has', 'have')} {subj}" + (f" ({v})" if v else "")
    if p == "owned_by" and obj:
        return f"{subj} {_verb(subj, 'belongs', 'belong')} to {obj}" + (f" ({v})" if v else "")
    if p == "located_at" and obj:
        return f"{subj} {_verb(subj, 'is', 'are')} at {obj}" + (f": {v}" if v else "")
    if p == "works_for" and obj:
        return f"{subj} {_verb(subj, 'works', 'work')} for {obj}" + (f" as {v}" if v else "")
    if p == "member_of" and obj:
        return f"{subj} {_verb(subj, 'belongs', 'belong')} to {obj}" + (f" ({v})" if v else "")
    if p == "from":
        return f"{subj} {_verb(subj, 'comes', 'come')} from {obj or v}" + (
            f" ({v})" if obj and v else ""
        )
    if p == "owes" and obj:
        return f"{subj} {_verb(subj, 'owes', 'owe')} {obj}: {v}"
    if p == "promised" and obj:
        return f"{subj} promised {obj}: {v}"
    if p == "agreed" and obj:
        return f"{subj} and {obj} agreed: {v}"
    if p == "related_to" and obj:
        return f"{subj} and {obj}: {v}"
    if p == "due":
        return f"{subj}: due {v}"
    head = f"{subj}, {obj}" if obj else subj
    return f"{head}: {v}" if v else head


def _names_then(f: FactRecord) -> tuple[str, str]:
    """The subject's and the object's names as the fact's text wrote them when it was stored (what its holders saw
    then): ``facts._text`` is '<subject> <predicate>[ <object>][: <value>]'."""
    text = f.text.removeprefix("no longer: ")
    if f.value and text.endswith(f": {f.value}"):
        text = text[: -len(f.value) - 2]
    mark = f" {f.predicate}"
    if f.object_id:
        at = text.find(f"{mark} ")
        if at < 0:
            return "", ""
        return text[:at], text[at + len(mark) + 1 :]
    return (text[: -len(mark)], "") if text.endswith(mark) else ("", "")


def _person(game: GameState, cid: str) -> str:
    if cid == PLAYER_ID:
        return game.player.name
    return next((c.name or c.id for c in cast(game) if c.id == cid), "")


def _then(game: GameState, f: FactRecord, eid: str, which: int, viewer: str) -> str:
    """An entity of ``f`` named for ``viewer``: 'you' for the viewer, a person by name, a thing or place as the fact
    named it when it was stored."""
    if eid == viewer:
        return "you"
    if person := _person(game, eid):
        return person
    then = _names_then(f)[which]
    return then or E.name(game, eid) or eid


def _now(game: GameState, eid: str) -> str:
    """An entity named for an omniscient role: a person by name, a thing or place by its current name and id."""
    if person := _person(game, eid):
        return person
    e = E.get(game, E.current_id(game, eid))
    return f"{e.name} [{e.id}]" if e else eid


def _subject(f: FactRecord, name: Callable[[str, int], str]) -> str:
    return name(f.subject_id, 0) if f.subject_id else f.subject_name


def omniscient_sentence(game: GameState, f: FactRecord) -> str:
    return sentence(
        f,
        _subject(f, lambda i, _w: _now(game, i)),
        _now(game, f.object_id) if f.object_id else "",
    )


# --- the keep order and the ceiling --------------------------------------------------------------------------------


def rank(f: FactRecord, event: EventRecord | None) -> int:
    """The keep order under a ceiling: names and aliases; facts from private events, and claims; promises, debts,
    deals and times due; the single-valued state predicates; the rest."""
    if f.predicate in _NAMES:
        return 0
    if f.kind == "claim" or (event is not None and not event.public):
        return 1
    if f.predicate in _DEALS:
        return 2
    if F.supersedes(F.PREDICATES[f.predicate]):
        return 3
    return 4


def _turn_key(f: FactRecord) -> tuple[int, int]:
    turn, _, n = f.id.removeprefix("F").partition(".")
    return (int(turn) if turn.isdigit() else 0, int(n) if n.isdigit() else 0)


def keep(
    lines: list[tuple[FactRecord, str, int]], ceiling: int
) -> tuple[list[tuple[FactRecord, str, int]], list[str]]:
    """Of (fact, line, rank), those that fit ``ceiling`` tokens, best rank first and newest first among equals; returns
    them and the ids cut."""
    order = sorted(lines, key=lambda x: (x[2], tuple(-n for n in _turn_key(x[0]))))
    kept, cut, total = [], [], 0
    for x in order:
        size = B.tokens(x[1]) + 1
        if total + size <= ceiling:
            kept.append(x)
            total += size
        else:
            cut.append(x[0].id)
    return kept, cut


# --- the actor's block --------------------------------------------------------------------------------------------


def notes_upto(game: GameState, cadence: str) -> int:
    """The last turn the notes cover: the turn before this one (the record lane finishes before an action starts), or
    at scene cadence the last turn of the last closed scene."""
    if cadence == "scene":
        return max((e.turn for e in game.ledger if e.scene < game.scene_index), default=0)
    return max(game.turn - 1, 0)


def _updated(game: GameState, f: FactRecord, known: set[str]) -> bool:
    """The viewer holds a later fact on the same subject and predicate (a claim included; on a multi-valued predicate,
    the same object): it has been told, or has seen, what came after ``f``."""
    multi = F.PREDICATES[f.predicate].arity == "multi"
    return any(
        x.id != f.id
        and x.kind != "ends"
        and x.predicate == f.predicate
        and (x.subject_id or x.subject_name) == (f.subject_id or f.subject_name)
        and (not multi or x.object_id == f.object_id)
        and _turn_key(x) > _turn_key(f)
        and x.event_id in known
        for x in game.facts
    )


def _source(game: GameState, f: FactRecord, e: EventRecord | None, cid: str) -> tuple[str, str]:
    """(a prefix, a suffix) saying where ``cid`` has the fact from."""
    turn = e.turn if e is not None else f.valid_from
    if f.kind == "claim":
        who = "you said" if f.speaker == cid else f"{_person(game, f.speaker) or 'someone'} says"
        return f"{who}: ", f" (turn {turn})"
    if e is None:
        return "", f" (turn {turn})"
    if e.source == EventSource.SEED:
        return "", " (from before the story)"
    if e.source == EventSource.REVEAL and e.actor_ids and cid not in e.actor_ids:
        teller = _person(game, e.actor_ids[0]) or "someone"
        conf = " in confidence" if e.scope == EventScope.CONFIDENTIAL else ""
        return "", f" ({teller} told you{conf}, turn {turn})"
    return "", f" (you were there, turn {turn})"


def _keys(texts: Iterable[str]) -> list[str]:
    return [E.key(t) for t in texts if t.strip()]


def is_about(f: FactRecord, about: set[str], keys: Iterable[str] = ()) -> bool:
    """The fact is about one of ``about``, or its subject is one the registry does not have and ``keys`` (the turn's
    texts as ``entities.key`` writes them) name it."""
    if f.subject_id in about or f.object_id in about:
        return True
    k = E.key(f.subject_name) if not f.subject_id else ""
    return bool(k) and any(f" {k} " in f" {t} " for t in keys)


def actor_lines(
    game: GameState, cid: str, texts: Iterable[str] = ()
) -> list[tuple[FactRecord, str, int, str]]:
    """Every line WHAT YOU HOLD could show ``cid``, before the guard and the ceiling: (fact, line, rank, the fact's
    own words: what the guard reads, without the source and the turn the line adds)."""
    known = set(game.knowledge.get(cid, []))
    events = {e.id: e for e in game.ledger}
    texts = list(texts)
    about = here(game, texts) - {cid}
    keys = _keys(texts)
    out = []
    for h in F.held_facts(game, cid):
        f = h.fact
        if h.status == "past" or f.predicate not in F.PREDICATES:
            continue
        # a fact about the actor alone is left to its record and its events; what was said about it is not (a liar
        # keeps to its own lie, and hears what others say of it)
        if not (is_about(f, about, keys) or (f.kind == "claim" and f.subject_id == cid)):
            continue
        if h.status == "outdated" and _updated(game, f, known):
            continue
        e = events.get(f.event_id)
        pre, post = _source(game, f, e, cid)
        body = sentence(
            f,
            _subject(f, lambda i, w, f=f: _then(game, f, i, w, cid)),
            _then(game, f, f.object_id, 1, cid) if f.object_id else "",
        )
        private = e is not None and not e.public
        line = f"- {pre}{body}{post}" + (" — not common knowledge" if private else "")
        out.append((f, line, rank(f, e), body))
    return out


def actor_block(
    game: GameState,
    cid: str,
    texts: Iterable[str] = (),
    *,
    cadence: str = "turn",
    ceiling: int = HELD_FACTS_TOKENS,
) -> Block:
    """WHAT YOU HOLD for ``cid``: its lines after the guard, within the ceiling, names first, then in the order the
    facts were recorded. ``texts``: what ``cid`` perceived of this turn's input."""
    texts = list(texts)
    # what the actor knows, and what its prompt shows it of where it is (the place, who is here)
    known_text = K.viewer_text(game, cid) + "\n" + P.public_scene(game, viewer=cid)
    data = FactsShown()
    clean = []
    for f, line, r, body in actor_lines(game, cid, texts):
        leaks = K.leaks(game, cid, body, known_text)
        if leaks:
            data.guarded.append(LeftOut(fact=f.id, span=leaks[0].span, reason=leaks[0].reason))
            continue
        clean.append((f, line, r))
    upto = notes_upto(game, cadence)
    head = (
        f"WHAT YOU HOLD (your notes on who and what is here, up to turn {upto}; what you have witnessed since is "
        "newer):\n"
    )
    kept, data.over_ceiling = keep(
        clean, ceiling - B.tokens(head)
    )  # the ceiling is the whole section's
    kept.sort(key=lambda x: (x[2] != 0, _turn_key(x[0])))
    data.shown = [f.id for f, _, _ in kept]
    section = B.Section(
        head,
        [line for _, line, _ in kept],
        "\n\n",
        vanish=True,
    )
    return Block(section, data)


# --- the director's and the adjudicator's block ---------------------------------------------------------------------


def _known_to(game: GameState, f: FactRecord) -> str:
    return ", ".join(_person(game, c) or c for c in F.holders(game, f))


def outdated(
    game: GameState, about: set[str], keys: Iterable[str] = ()
) -> list[tuple[FactRecord, FactRecord, list[str]]]:
    """Who still holds an old version, of facts about ``about`` or held by someone present: (the old fact, the fact
    that closed it, its holders who have not been brought up to date), present holders first. The player is left
    out (nobody directs them), and so is a holder who holds a later fact on the same subject and predicate."""
    present = set(game.scene.present_character_ids)
    out = []
    for o in F.outdated_holders(game):
        f = o.fact
        if f.predicate in OUTDATED_LEFT_OUT or f.predicate not in F.PREDICATES:
            continue
        who = [
            h
            for h in o.holders
            if h != PLAYER_ID and not _updated(game, f, set(game.knowledge.get(h, [])))
        ]
        if not who or not (is_about(f, about, keys) or any(h in present for h in who)):
            continue
        who.sort(key=lambda h: h not in present)
        out.append((f, o.closed_by, who))
    out.sort(key=lambda x: not any(h in present for h in x[2]))
    return out


def _outdated_line(game: GameState, f: FactRecord, closer: FactRecord, who: list[str]) -> str:
    names = [_person(game, h) or h for h in who]
    holders = names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"
    believe = "still believes" if len(names) == 1 else "still believe"
    if f.kind == "claim":
        believe = f"{'still takes' if len(names) == 1 else 'still take'} as true what {_person(game, f.speaker) or 'someone'} said:"
    since = (
        f"since turn {closer.valid_from} that no longer holds"
        if closer.kind == "ends"
        else f"since turn {closer.valid_from}: [{closer.id}] {omniscient_sentence(game, closer)}"
    )
    missed = "was not there" if len(names) == 1 else "were not there"
    return (
        f"- {holders} {believe} [{f.id}] {omniscient_sentence(game, f)} (turn {f.valid_from}); "
        f"{since}; {holders} {missed}."
    )


_GROUPS = ("Who still holds an old version:", "What was only said:", "What holds:")
_OLD, _SAID = -2, -1  # the ranks of FACTS's first two lists: kept before what holds


def planner_block(
    game: GameState,
    texts: Iterable[str] = (),
    *,
    cadence: str = "turn",
    ceiling: int = FACTS_TOKENS,
) -> Block:
    """FACTS for the director and the adjudicator. ``texts``: this turn's input (and the proposals, for the
    adjudicator)."""
    texts = list(texts)
    about = here(game, texts)
    keys = _keys(texts)
    events = {e.id: e for e in game.ledger}
    data = FactsShown()
    lines: list[tuple[FactRecord, str, int]] = []
    old_rows = outdated(game, about, keys)
    for f, closer, who in old_rows:
        lines.append((f, _outdated_line(game, f, closer, who), _OLD))
    established = {
        (f.subject_id or f.subject_name, f.predicate): f
        for f in F.open_facts(game)
        if f.kind == "established"
    }
    for f in F.open_facts(game):
        if f.predicate not in F.PREDICATES or not is_about(f, about, keys):
            continue
        e = events.get(f.event_id)
        if f.kind == "claim":
            record = established.get((f.subject_id or f.subject_name, f.predicate))
            beside = (
                f" — the record: [{record.id}] {omniscient_sentence(game, record)}"
                if record is not None and F.supersedes(F.PREDICATES[f.predicate])
                else ""
            )
            speaker = _person(game, f.speaker) or "someone"
            line = (
                f"- [{f.id}] {speaker} says: {omniscient_sentence(game, f)} (turn {f.valid_from}; heard by "
                f"{_known_to(game, f)}){beside}"
            )
            lines.append((f, line, _SAID))
            continue
        known = f" (known to: {_known_to(game, f)})" if e is not None and not e.public else ""
        lines.append((f, f"- [{f.id}] {omniscient_sentence(game, f)}{known}", rank(f, e)))
    upto = notes_upto(game, cadence)
    head = f"FACTS (the record, up to turn {upto}, about who and what is here):\n"
    # the ceiling is the whole section's: its head and the three group heads come off it
    over = B.tokens(head) + sum(B.tokens(h) + 1 for h in _GROUPS)
    kept, data.over_ceiling = keep(lines, ceiling - over)
    shown = {id(x) for x in kept}
    groups = [
        ("Who still holds an old version:", [x for x in lines if x[2] == _OLD and id(x) in shown]),
        ("What was only said:", [x for x in lines if x[2] == _SAID and id(x) in shown]),
        ("What holds:", [x for x in lines if x[2] >= 0 and id(x) in shown]),
    ]
    items: list[str] = []
    for group, rows in groups:
        if not rows:
            continue
        ordered = sorted(rows, key=lambda x: _turn_key(x[0])) if group == "What holds:" else rows
        items.append(group)
        items += [line for _, line, _ in ordered]
        data.shown += [f.id for f, _, _ in ordered]
    data.outdated = [
        f"{f.id}:{h}" for (f, _, who) in old_rows if any(f.id == s for s in data.shown) for h in who
    ]
    section = B.Section(
        head,
        items,
        "\n\n",
        vanish=True,
    )
    return Block(section, data)


def action_texts(action: PlayerAction) -> list[str]:
    """What an omniscient role reads of the player's turn, for the names in it."""
    return [action.speech, *action.physical_actions, action.summary]


def proposal_texts(proposals: dict[str, ActorProposal]) -> list[str]:
    return [
        x
        for p in proposals.values()
        for x in (
            p.intent,
            p.speech_intent,
            p.action,
            *p.proposed_events,
            *(r.fact for r in p.reveals),
        )
    ]


# the lines of the director's and the adjudicator's rules that their FACTS rule extends (TASK-067)
DIRECTOR_ANCHOR = "Never direct an NPC to use, mention or hint at something they do not know."
ADJUDICATOR_ANCHOR = "the player's private_speech without being in private_to_ids."
DIRECTOR_RULE = """ FACTS lists what holds, who still holds an old version, and what was only said: a character \
acts on the version they hold. That gap is material: a beat may let them act on it, be found out or be put right. \
Never direct an NPC by a version they do not hold."""

ADJUDICATOR_RULE = """
- FACTS lists who still holds an old version. An NPC who holds one acts on it: accept the act as an attempt, with \
the outcome the record gives it ("she looks in the bag: the pen is not there"). Never reject it for contradicting \
established state, and do not correct the belief unless the beat shows the NPC otherwise. A proposal that uses a \
version the NPC does not hold (one they never saw or were told) is modified or rejected."""


def with_rule(system: str, anchor: str, rule: str) -> str:
    """``system`` with ``rule`` added right after ``anchor`` (which must be in it once)."""
    if system.count(anchor) != 1:
        msg = "the rule's anchor is not in the system prompt exactly once"
        raise ValueError(msg)
    return system.replace(anchor, anchor + rule)


def is_thing(game: GameState, eid: str) -> bool:
    e = E.get(game, eid)
    return e is not None and e.kind == EntityKind.ITEM
