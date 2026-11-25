"""The entity registry (TASK-035): one record for each place, thing and faction of a game, with its aliases.

Matching (TASK-035.2) works inside one kind and never across kinds: an exact id; then an exact name or alias once
case, articles and punctuation are normalised (``key``). Anything else is a new entity. There is no partial match and
no word overlap: a wrong merge is worse than a duplicate (RES-006 §6). On the archived games this cascade made no
wrong merge and joined about 2 % of the place strings that named one place (EXP-068), so a model joins two names by
choosing a listed id, never by writing a name twice (TASK-035.3); a newer entity it declares the same as an older one
is merged into it (``merge``). Characters are entities by their ids and keep their own rules (``ids``), which add one
more step: a first name nobody else shares."""

import re
import unicodedata
from typing import TYPE_CHECKING

from .enums import EntityKind, EntitySource
from .ids import cast, resolve_one
from .state import Entity

if TYPE_CHECKING:
    from .state import GameState

# what a normalised name drops: articles anywhere ("the common room of the Standing Stone" is "common room of
# Standing Stone"), and every character that is neither a letter nor a digit
_ARTICLES = frozenset({"a", "an", "the"})
_APOSTROPHES = str.maketrans(
    {"\N{RIGHT SINGLE QUOTATION MARK}": "'", "\N{LEFT SINGLE QUOTATION MARK}": "'", "`": "'"}
)
_NON_WORD = re.compile(r"[^\w]+")

PREFIX = {EntityKind.PLACE: "p", EntityKind.ITEM: "i", EntityKind.FACTION: "f"}
# the places the planner is shown with their ids (TASK-035.6): the scene's, those named this turn, the most recent
LISTED_PLACES = 12


def normalise(text: str) -> str:
    """The key two names must share to be one: lowercase, no accents, no articles, no punctuation; a possessive
    keeps its letters ("Mira's case" is "miras case")."""
    text = unicodedata.normalize("NFKD", (text or "").translate(_APOSTROPHES))
    text = "".join(ch for ch in text if not unicodedata.combining(ch)).lower().replace("'", "")
    return " ".join(w for w in _NON_WORD.sub(" ", text).split() if w not in _ARTICLES)


def key(text: str) -> str:
    """The key a name is matched by, the same for every kind. A place's whole string, never its head before a dash:
    "Orison — Deck 2, mess deck" and "Orison — Deck 4, boiler room" are two places (EXP-068.F1)."""
    return normalise(text)


def _keys(e: Entity) -> set[str]:
    return {k for k in (key(e.name), *(key(a) for a in e.aliases)) if k}


def current_id(game: GameState, eid: str) -> str:
    """``eid`` after the merges it went through (the id it became), else itself."""
    seen = set()
    while eid in game.entity_merges and eid not in seen:
        seen.add(eid)
        eid = game.entity_merges[eid]
    return eid


def get(game: GameState, eid: str) -> Entity | None:
    """The entity whose id is ``eid`` (any case, brackets allowed: '[p3]'), following merges."""
    eid = current_id(game, (eid or "").strip().strip("[]").lower())
    return next((e for e in game.entities if e.id == eid), None)


def of_kind(game: GameState, kind: EntityKind) -> list[Entity]:
    return [e for e in game.entities if e.kind == kind]


def find(game: GameState, kind: EntityKind, text: str) -> str | None:
    """The id of the entity of ``kind`` that ``text`` names by its id, or by its name or an alias (``key``); None if
    none does, or if two share the name (ambiguous: left apart)."""
    raw = (text or "").strip()
    if not raw:
        return None
    if kind == EntityKind.CHARACTER:
        return resolve_one(game, raw)
    if (e := get(game, raw)) is not None:
        return e.id if e.kind == kind else None
    k = key(raw)
    hits = [e.id for e in of_kind(game, kind) if k and k in _keys(e)]
    return hits[0] if len(hits) == 1 else None


def next_id(game: GameState, kind: EntityKind) -> str:
    """A new id of ``kind`` no entity, no merged id and (for an item) no carried item has."""
    prefix = PREFIX[kind]
    taken = {e.id for e in game.entities} | set(game.entity_merges)
    if kind == EntityKind.ITEM:
        taken |= {i.id for i in game.inventory}
    nums = [int(m[1]) for t in taken if (m := re.fullmatch(rf"{prefix}(\d+)", t))]
    return f"{prefix}{max(nums, default=0) + 1}"


def add(
    game: GameState,
    kind: EntityKind,
    name: str,
    *,
    description: str = "",
    source: EntitySource = EntitySource.PLAY,
    eid: str = "",
) -> Entity:
    """A new entity of ``kind`` (``eid``: its id, else a new one)."""
    e = Entity(
        id=eid or next_id(game, kind),
        kind=kind,
        name=" ".join(name.split()),
        description=description.strip(),
        source=source,
        first_turn=game.turn,
        last_turn=game.turn,
    )
    game.entities.append(e)
    return e


def register(
    game: GameState,
    kind: EntityKind,
    name: str,
    *,
    description: str = "",
    source: EntitySource = EntitySource.PLAY,
) -> str | None:
    """The id of what ``name`` names: a known entity of ``kind`` (``find``), else a new provisional one. None for
    an empty name."""
    if not (name or "").strip():
        return None
    eid = find(game, kind, name)
    if eid is None:
        return add(game, kind, name, description=description, source=source).id
    touch(game, eid)
    return eid


def touch(game: GameState, eid: str) -> None:
    if (e := get(game, eid)) is not None:
        e.last_turn = max(e.last_turn, game.turn)


def name(game: GameState, eid: str) -> str:
    """The entity's name, for a prompt or the player (never its raw id); '' if there is none."""
    e = get(game, eid)
    return e.name if e else ""


def label(game: GameState, eid: str) -> str:
    """'the Standing Stone, common room [p3]': a planner's view of an entity."""
    e = get(game, eid)
    return f"{e.name} [{e.id}]" if e else ""


def title(game: GameState, eid: str) -> str:
    """'Galley (Deck 2)': a place's name and, when it is part of another (TASK-037.1), that one's; '' for none."""
    e = get(game, eid)
    if e is None:
        return ""
    up = get(game, e.parent_id) if e.parent_id else None
    return f"{e.name} ({up.name})" if up is not None and key(up.name) not in key(e.name) else e.name


def set_place(game: GameState, eid: str) -> None:
    """Put the scene in the place ``eid``: its id and, for every reader of ``scene.location`` (the header, every
    viewer), its name with its parent's (``title``)."""
    e = get(game, eid)
    if e is None:
        return
    game.scene.place_id, game.scene.location = e.id, title(game, e.id)
    touch(game, e.id)


def place_of(game: GameState, location: str) -> str:
    """The id of the place a location string names, registered as a provisional place if it is new ('' for none)."""
    return register(game, EntityKind.PLACE, location) or ""


def merge(game: GameState, newer: str, older: str) -> str:
    """Merge the entity ``newer`` into ``older`` (the same kind; the older keeps its id, the newer's names become its
    aliases, and every reference to the newer is moved to it). Returns the change note, or '' if the merge is not
    allowed: unknown ids, different kinds, or two items the player carries at once. A merge is
    state, so undo and a fork take it back with the snapshot."""
    a, b = get(game, newer), get(game, older)
    if a is None or b is None or a.id == b.id or a.kind != b.kind:
        return ""
    if (a.first_turn, game.entities.index(a)) < (b.first_turn, game.entities.index(b)):
        a, b = b, a  # the older keeps its id, whichever way round the model put them
    if a.kind == EntityKind.ITEM:
        carried = {i.id for i in game.inventory}
        if a.id in carried and b.id in carried:
            return ""
        for i in game.inventory:
            if i.id == a.id:
                i.id = b.id
    for alias in (a.name, *a.aliases):
        if key(alias) and key(alias) not in _keys(b):
            b.aliases.append(alias)
    b.description = b.description or a.description
    b.last_turn = max(a.last_turn, b.last_turn)
    _merge_records(game, a, b)
    if game.scene.place_id == a.id:
        game.scene.place_id = (
            b.id
        )  # the scene keeps the name it was given: it is now an alias of the older place
    for ev in game.ledger:
        if ev.place_id == a.id:
            ev.place_id = b.id
    game.time_places = list(dict.fromkeys(b.id if p == a.id else p for p in game.time_places))
    if game.climax_location == a.id:
        game.climax_location = b.id
    game.entities.remove(a)
    game.entity_merges[a.id] = b.id
    return f"{a.name} [{a.id}] is {b.name} [{b.id}]"


def _merge_records(game: GameState, a: Entity, b: Entity) -> None:
    """TASK-037: what the records of ``a`` hold goes to ``b``. Two places: the things of both (the older's first), the
    ways of both (merged; one between them is dropped), its parent and its parts, where characters were last seen.
    Two things: the older takes the newer's place in whichever place held it."""
    for p in of_kind(game, EntityKind.PLACE):
        if a.id in p.thing_ids:  # a thing merged: one entry, the older's
            p.thing_ids = [b.id if t == a.id else t for t in p.thing_ids]
            p.thing_ids = list(dict.fromkeys(p.thing_ids))
    if a.kind != EntityKind.PLACE:
        return
    b.thing_ids = list(dict.fromkeys([*b.thing_ids, *a.thing_ids]))
    a.thing_ids = []
    for lk in a.links:
        if lk.to != b.id and not any(x.to == lk.to for x in b.links):
            b.links.append(lk)
    b.links = [lk for lk in b.links if lk.to != a.id]
    for p in of_kind(game, EntityKind.PLACE):
        if p.id == b.id:
            continue
        if any(lk.to == a.id for lk in p.links):
            moved = [lk for lk in p.links if lk.to == a.id]
            p.links = [lk for lk in p.links if lk.to != a.id]
            if not any(lk.to == b.id for lk in p.links):
                p.links.append(moved[0].model_copy(update={"to": b.id}))
        if p.parent_id == a.id:
            p.parent_id = b.id
    b.parent_id = b.parent_id or (a.parent_id if a.parent_id != b.id else "")
    b.note = b.note or a.note
    b.visited_turn = max(a.visited_turn, b.visited_turn)
    game.last_seen = {cid: b.id if pid == a.id else pid for cid, pid in game.last_seen.items()}


def listed_places(game: GameState, text: str = "", limit: int = LISTED_PLACES) -> list[Entity]:
    """The places a planner is shown with their ids (TASK-035.6): the scene's, those ``text`` names (this turn's
    input), then the most recently visited or named, to ``limit``."""
    places = of_kind(game, EntityKind.PLACE)
    here = [e for e in places if e.id == game.scene.place_id]
    k = f" {key(text)} "
    named = [e for e in places if any(f" {n} " in k for n in _keys(e))] if text.strip() else []
    recent = sorted(places, key=lambda e: (e.last_turn, e.first_turn), reverse=True)
    out: list[Entity] = []
    for e in [*here, *named, *recent]:
        if e not in out:
            out.append(e)
    return out[:limit]


def known_ids(game: GameState) -> set[str]:
    """Every id a planner may name: the player's, the cast's, the registry's and those merged away."""
    return {
        "player",
        *(c.id for c in cast(game)),
        *(e.id for e in game.entities),
        *game.entity_merges,
    }


def seed(game: GameState) -> list[str]:
    """Seed the registry from the ingested card (TASK-035.7): the places, things and factions its analysis names,
    each as the card writes it, then the opening scene's place. Returns the change notes."""
    a = game.base.analysis
    notes = []
    for kind, named in (
        (EntityKind.PLACE, a.places if a else []),
        (EntityKind.ITEM, a.things if a else []),
        (EntityKind.FACTION, a.factions if a else []),
    ):
        for n in named:
            if n.name.strip() and find(game, kind, n.name) is None:
                e = add(game, kind, n.name, description=n.description, source=EntitySource.CARD)
                notes.append(f"{kind}: {e.name} [{e.id}]")
    if game.scene.location.strip():
        set_place(
            game,
            register(game, EntityKind.PLACE, game.scene.location, source=EntitySource.CARD) or "",
        )
    return notes


def ensure_places(game: GameState) -> None:
    """A save from before the registry: each distinct location string becomes a provisional place, whole
    (EXP-068.F1: a split at its dash merges different places), and the scene, the ledger, the clock and the
    climax's place get their ids. Does nothing for a game that has its places."""
    if game.scene.place_id or not game.scene.location.strip():
        return
    ids: dict[str, str] = {}
    turns: dict[str, list[int]] = {}

    def pid(location: str, turn: int) -> str:
        if location not in ids:
            ids[location] = (
                find(game, EntityKind.PLACE, location) or add(game, EntityKind.PLACE, location).id
            )
        turns.setdefault(ids[location], []).append(turn)
        return ids[location]

    for ev in game.ledger:
        if ev.location.strip() and not ev.place_id:
            ev.place_id = pid(ev.location, ev.turn)
    game.time_places = [
        p if get(game, p) else pid(p, game.time_set_turn) for p in game.time_places if p.strip()
    ]
    if game.climax_location and get(game, game.climax_location) is None:
        game.climax_location = pid(game.climax_location, game.turn)
    here = pid(game.scene.location, game.turn)
    for (
        item
    ) in game.inventory:  # what the player carries is registered under the id it has (TASK-035.8)
        if item.id and get(game, item.id) is None:
            add(game, EntityKind.ITEM, item.name, eid=item.id)
    for eid, ts in turns.items():
        if (e := get(game, eid)) is not None and e.source == EntitySource.PLAY:
            e.first_turn, e.last_turn = min(ts), max(ts)
    set_place(game, here)
