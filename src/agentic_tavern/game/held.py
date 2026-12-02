"""Held facts in the actor's prompt (TASK-067, RES-006 §6): the fact store read by the actors.

``[facts] prompts`` lists the roles that read it (``actor`` is the one role so far); a role not listed gets today's
prompt, byte for byte.

An actor gets WHAT YOU HOLD: the facts it holds about who and what is here (``here``) and those the turn asks about
(``[facts] asked``: by the turn's words, ``asked``, or by similarity to the turn, ``similar``), less those it knows to have
ended and those whose event its prompt already lists raw. An old version reads as a current one (the actor does not
know it is old). Each line says where the actor has
it from (it was there, someone told it, someone said it, it said it) and, when its event was private, that it is not
common knowledge; the other holders are never named. Each line is checked with the leak guard (``knowledge.leaks``)
against what the actor knows and left out when flagged.

The block keeps to its ceiling, the most useful facts first (``rank``). Nothing here writes to the store, the ledger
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
    from collections.abc import Callable, Iterable, Mapping

    from .state import EventRecord, FactRecord, GameState

HELD_FACTS_TOKENS = 600  # an actor's WHAT YOU HOLD (step 0)
_DEALS = frozenset({"promised", "owes", "agreed", "due"})
_NAMES = frozenset({"name", "alias"})
_PASSING = frozenset({"state", "status", "located_at"})
ASKED_WORDS = (
    2  # a fact shares this many content words with the turn's text: the turn asks about it
)
ASKED_LINES = (
    6  # so many of them at most, the rarest words first, stand with the names under the ceiling
)
_ASKED = 0  # their keep rank
ASKED_FLOOR = 0.33  # [facts] asked = "similarity" (TASK-070): a fact this similar to the turn or more is asked about
ASKED_TOP = (
    2  # and the most similar of all, though already in by who is here, go first under the ceiling
)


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
    turn's input as the viewer perceived it) name."""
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
    # the object is named apart only when the value does not already name it
    head = f"{subj}, regarding {obj}" if obj and obj.lower() not in v.lower() else subj
    return f"{head}: {v}" if v else head


_SENTENCES = frozenset(
    {"name", "alias", "held_by", "owned_by", "located_at", "works_for", "member_of", "from"}
    | {"owes", "promised", "agreed", "related_to"}
)


def _said(f: FactRecord, who: str, subj: str, obj: str, body: str) -> str:
    """A claim as a line's words: the speaker, then the fact. A fact with no sentence of its own ('<subject>: <value>')
    is worded 'Katya Orlova says of you: …', or 'you said: …' when the speaker spoke of itself, so the subject is not
    said twice."""
    if f.predicate in _SENTENCES or not f.value.strip():
        return f"{who}: {body}"
    v = f.value.strip()
    rest = f"regarding {obj}: {v}" if obj and obj.lower() not in v.lower() else v
    if f.subject_id and f.subject_id == f.speaker:
        return f"{who}: {rest}"
    return f"{who} of {subj}: {rest}"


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
    named it when it was stored; '' when it has no name. A thing is named by the head of that name: the registry names
    a thing as the scene's list wrote it, pose and all ('the small brass slide rule, held out across the baize in
    Katya's hand'), and 20 turns on the pose reads as a fact (9 of 100 lines read by hand)."""
    if eid == viewer:
        return "you"
    if person := _person(game, eid):
        return person
    then = _names_then(f)[which] or E.name(game, eid)
    e = E.get(game, eid)
    if e is not None and e.kind == EntityKind.ITEM:
        then = then.split(", ")[0]
    return then


def _subject(f: FactRecord, name: Callable[[str, int], str]) -> str:
    return name(f.subject_id, 0) if f.subject_id else f.subject_name


# --- the keep order and the ceiling --------------------------------------------------------------------------------


def rank(f: FactRecord, event: EventRecord | None) -> int:
    """The keep order under a ceiling: names and aliases; facts from private events, and claims; promises, debts,
    deals and times due; the single-valued state predicates; the rest; and last a condition, a status or a
    whereabouts, which once its event has left the prompt was a passing one in 6 of 6 lines read by hand."""
    if f.predicate in _NAMES:
        return 0
    if f.predicate in _PASSING:
        return 5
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
    """(a claim's speaker as the line names it, a suffix) saying where ``cid`` has the fact from."""
    turn = e.turn if e is not None else f.valid_from
    if f.kind == "claim":
        who = "you said" if f.speaker == cid else f"{_person(game, f.speaker) or 'someone'} says"
        return who, f" (turn {turn})"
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


_ENDINGS = ("ing", "ed", "es", "s")
_STEM = 4  # letters a word keeps when an ending comes off


def _stems(text: str, names: set[str]) -> set[str]:
    """The content words of ``text`` (four letters or more, as the recall's evidence reads them), less ``names``,
    each without a plural or verb ending so 'designs' meets 'design'."""
    out = set()
    for w in K._words(text) - names:  # noqa: SLF001 - the same words the recall's evidence uses
        end = next((e for e in _ENDINGS if w.endswith(e) and len(w) - len(e) >= _STEM), "")
        out.add(w.removesuffix(end))
    return out


def asked(game: GameState, facts: list[FactRecord], texts: Iterable[str]) -> set[str]:
    """The ids of the facts of ``facts`` the turn's ``texts`` ask about: those that share ``ASKED_WORDS`` content words
    with them, people's names apart (a name is in every fact about its bearer); at most ``ASKED_LINES``, the facts
    whose shared words are rarest among ``facts`` first. Matching by the words is what brings in a fact whose subject
    is not in the scene ('what was holding the bulkhead release up?' and the glove wedged into it): of ten built
    cases, the selection by who is here alone left the asked fact out of four."""
    names = {
        w
        for name in (game.player.name, *(c.name for c in cast(game)))
        for w in K._words(name)  # noqa: SLF001
    }
    want = set().union(*(_stems(t, names) for t in texts)) if texts else set()
    if not want:
        return set()
    words = {f.id: _stems(f.text, names) for f in facts}
    df: dict[str, int] = {}
    for ws in words.values():
        for w in ws:
            df[w] = df.get(w, 0) + 1
    score = {
        i: sum(1 / df[w] for w in ws & want)
        for i, ws in words.items()
        if len(ws & want) >= ASKED_WORDS
    }
    return set(sorted(score, key=lambda i: -score[i])[:ASKED_LINES])


def similar(sims: Mapping[str, float], among: Iterable[str]) -> set[str]:
    """The ids the turn asks about by similarity (TASK-070), each at least ``ASKED_FLOOR``: of ``among`` (what the
    selection by who is here leaves out) at most ``ASKED_LINES``, the most similar first, and the ``ASKED_TOP`` most
    similar of all. Ranked with the facts already in, an asked fact came in the first six in 15 of 24 held-out lines,
    ranked among the rest in 21; a fact already in that the turn asks about is kept first under the ceiling (one of
    TASK-067's built cases ranks first of 42 and was cut)."""
    ok = [i for i in sims if sims[i] >= ASKED_FLOOR]
    rest = set(among)
    best = sorted(ok, key=lambda i: -sims[i])
    return set([i for i in best if i in rest][:ASKED_LINES] + best[:ASKED_TOP])


def actor_lines(
    game: GameState,
    cid: str,
    texts: Iterable[str] = (),
    *,
    sims: Mapping[str, float] | None = None,
    every: bool = False,
    chosen: set[str] | None = None,
) -> list[tuple[FactRecord, str, int, str]]:
    """Every line WHAT YOU HOLD could show ``cid``, before the guard and the ceiling: (fact, line, rank, the fact's
    own words: what the guard reads, without the source and the turn the line adds). ``sims``: each fact's
    similarity to the turn, by id ([facts] asked = "similarity"); None: the turn's words choose (``asked``).
    ``every``: every held fact the block could show, as if the turn asked for all (what ``candidates`` scores).
    ``chosen``: filled with the ids of the facts the turn asks about."""
    known = set(game.knowledge.get(cid, []))
    events = {e.id: e for e in game.ledger}
    texts = list(texts)
    about = here(game, texts) - {cid}
    keys = _keys(texts)
    held = [
        (h, is_about(h.fact, about, keys) or (h.fact.kind == "claim" and h.fact.subject_id == cid))
        for h in F.held_facts(game, cid)
        if h.status != "past" and h.fact.predicate in F.PREDICATES
    ]
    if every:
        wanted = {h.fact.id for h, _ in held}
    elif sims is not None:
        wanted = similar(sims, [h.fact.id for h, is_here in held if not is_here])
    else:
        wanted = asked(game, [h.fact for h, _ in held], texts)
    if chosen is not None and not every:
        chosen |= wanted
    out = []
    for h, is_here in held:
        f = h.fact
        # a fact about the actor alone is left to its record and its events; what was said about it is not (a liar
        # keeps to its own lie, and hears what others say of it); what the turn asks about is in wherever it is
        if not (f.id in wanted or is_here):
            continue
        if h.status == "outdated" and _updated(game, f, known):
            continue
        e = events.get(f.event_id)
        who, post = _source(game, f, e, cid)
        subj = _subject(f, lambda i, w, f=f: _then(game, f, i, w, cid))
        obj = _then(game, f, f.object_id, 1, cid) if f.object_id else ""
        if not subj or (f.object_id and not obj):  # an entity with no name: a raw id is no note
            continue
        body = sentence(f, subj, obj)
        private = e is not None and not e.public
        words = _said(f, who, subj, obj, body) if who else body
        line = f"- {words}{post}" + (" — not common knowledge" if private else "")
        out.append((f, line, _ASKED if f.id in wanted and not every else rank(f, e), body))
    return out


def candidates(
    game: GameState, cid: str, listed: Iterable[str] = ()
) -> list[tuple[FactRecord, str]]:
    """What [facts] asked = "similarity" scores against the turn (TASK-070): every fact ``cid``'s block could show,
    with its own words, less those whose event ``listed`` has (the prompt lists it raw; a name stays)."""
    listed = set(listed)
    return [
        (f, body)
        for f, _, _, body in actor_lines(game, cid, every=True)
        if f.event_id not in listed or f.predicate in _NAMES
    ]


def actor_block(
    game: GameState,
    cid: str,
    texts: Iterable[str] = (),
    *,
    listed: Iterable[str] = (),
    cadence: str = "turn",
    ceiling: int = HELD_FACTS_TOKENS,
    sims: Mapping[str, float] | None = None,
) -> Block:
    """WHAT YOU HOLD for ``cid``: its lines after the guard, within the ceiling, names first, then in the order the
    facts were recorded. ``texts``: what ``cid`` perceived of this turn's input. ``listed``: the ids of the events the
    actor's prompt lists raw (``prompts.listed_raw``): a fact of one of them is left out, since the prompt already
    says it (at turn 40 three lines in four of the block were such repeats, and the ceiling cut what was not); a
    name or an alias stays. ``sims``: each candidate's similarity to the turn (``candidates``; [facts] asked =
    "similarity", TASK-070); None: the turn's words choose."""
    texts = list(texts)
    listed = set(listed)
    # what the actor knows, and what its prompt shows it of where it is (the place, who is here)
    known_text = K.viewer_text(game, cid) + "\n" + P.public_scene(game, viewer=cid)
    data = FactsShown(asked_by="similarity" if sims is not None else "words")
    clean = []
    chosen: set[str] = set()
    lines = actor_lines(game, cid, texts, sims=sims, chosen=chosen)
    if sims is not None:
        data.similarity = {i: round(sims[i], 3) for i in sorted(chosen, key=lambda i: -sims[i])}
    for f, line, r, body in lines:
        if f.event_id in listed and f.predicate not in _NAMES:
            data.listed.append(f.id)
            continue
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
