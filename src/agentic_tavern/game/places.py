"""Places with state (TASK-037): a place keeps its things and its links, and the scene's return to it restores them.

A thing (an item of the registry) is in one place (the place's ``thing_ids``), or carried by the player (the
inventory), or gone, with the reason (``Entity.gone``). The scene's notable objects are the names of the things in the
scene's place (``sync``): leaving a place leaves its things in it, and entering a known place shows them again. The
adjudicator keeps a thing by writing its id in front of it (``[i4] the planner, closed``); a line with no id is the
thing here it names exactly (``entities.key``), else the one thing it names wherever it is (``named``, TASK-044.1),
else a new thing. A thing listed in a second place is refused at the
check (``planner_checks``) and, if it is still there after the retry, moved.

Every change is state: undo and a fork take it back with the snapshot, like the registry's merges (RES-006 §3 rule 2).
"""

import re
from typing import TYPE_CHECKING

from . import entities as E
from . import scene_clock as SC
from . import time_labels as T
from .enums import EntityKind, EntitySource, LinkState
from .ids import cast
from .llm_schemas import CarriedItem
from .state import PlaceLink
from .world import carry, find_item, same_item

if TYPE_CHECKING:
    from .llm_schemas import TimeChange
    from .state import Entity, GameState

# the most things a place keeps: past it, the thing least in play is dropped (it is gone, 'not kept'; TASK-053.3)
PLACE_THINGS = 12
# a thing named in the accepted events of this many last turns (this one included) is in play: the cap keeps it
PLAY_TURNS = 3
# where a thing is, other than a place
CARRIED, GONE = "player", "gone"

# an unlisted line on the turn of a return is a stored thing written anew when it shares this much of its words
ALIKE = 0.5
# what a model writes for a thing that is gone, in place of an empty string (TASK-040, rung 1: "empty")
_GONE_WORDS = frozenset({"empty", "gone", "none", "nothing", "removed", "cleared", "cleared away"})
# TASK-044.1 (measured on EXP-086's item births, TASK-044 Log): a line with no id is a thing near (here, carried, in
# the place just left, or one the card names that is nowhere yet) when their heads (``head``) end on the same word and
# share this much of their words; a thing far (in another place, or left out of a list) only by the same head of
# HEAD_WORDS words or more. A head of fewer words names a thing near only by the same head ('the ledger' is not 'the
# property ledger'; 'the front door' is not the back room's door; 'the port handrail' is the port handrail)
NEAR_ALIKE = 0.5
HEAD_WORDS = 2
# the reasons a thing is gone that a later list may take back: the story did not end it, a list left it out
_TAKEN_BACK = ("left out of the place's list", "not kept")

_ID = re.compile(r"\s*\[?(i\d+)\]?(?![\w'])\W*", re.IGNORECASE)
_LABELLED_ID = re.compile(r"\s*[\[(]\s*(i\d+)\s*[\])]", re.IGNORECASE)
# a list line holding several things, each after a semicolon with its id ('the whisky …; [i19] The coffee cup …;
# [i20] …'): one line each. An id after a name without one ('the planner [i4], closed') is that thing's label
_NEXT_THING = re.compile(r"\s*;\s*(?=\[\s*i\d+\s*\])", re.IGNORECASE)


def split_id(text: str) -> tuple[str, str]:
    """('i4', 'the planner, closed') from '[i4] the planner, closed', or from 'the planner [i4], closed' (a planner
    echoing the label it was shown); ('', text) if it holds no item id. The text keeps no id (TASK-043.2)."""
    text = text or ""
    if m := _ID.match(text):
        return m[1].lower(), _LABELLED_ID.sub("", text[m.end() :]).strip(" ,;")
    ids = _LABELLED_ID.findall(text)
    rest = " ".join(_LABELLED_ID.sub("", text).split()).replace(" ,", ",").strip(" ,;")
    return (ids[0].lower() if len(ids) == 1 else ""), rest


def split_lines(lines: list[str]) -> list[str]:
    """The lines of a things list, a line that holds several things with their ids split into one line each
    (TASK-043.2: Leo's office list at turn 0 was one thing whose name held '[i19]' … '[i25]')."""
    out: list[str] = []
    for line in lines:
        out += [p.strip() for p in _NEXT_THING.split(line or "") if p.strip(" ;,")]
    return out


def place(game: GameState, pid: str) -> Entity | None:
    e = E.get(game, pid)
    return e if e is not None and e.kind == EntityKind.PLACE else None


def here(game: GameState) -> Entity | None:
    return place(game, game.scene.place_id)


def things(game: GameState, pid: str) -> list[Entity]:
    """The things in the place ``pid``, in their order."""
    p = place(game, pid)
    return [t for tid in (p.thing_ids if p else []) if (t := E.get(game, tid)) is not None]


def where(game: GameState, tid: str) -> str:
    """Where the thing ``tid`` is: a place id, CARRIED, GONE, or '' (no such thing)."""
    tid = E.current_id(game, (tid or "").strip().strip("[]").lower())
    if any(i.id == tid for i in game.inventory):
        return CARRIED
    for p in E.of_kind(game, EntityKind.PLACE):
        if tid in p.thing_ids:
            return p.id
    t = E.get(game, tid)
    return GONE if t is not None and t.kind == EntityKind.ITEM else ""


def _remove(game: GameState, tid: str) -> str:
    """Take ``tid`` out of whichever place holds it; returns that place's id ('' if none did)."""
    for p in E.of_kind(game, EntityKind.PLACE):
        if tid in p.thing_ids:
            p.thing_ids.remove(tid)
            return p.id
    return ""


def put(game: GameState, tid: str, pid: str) -> None:
    """Put the thing ``tid`` in the place ``pid`` (out of any other: one home)."""
    p = place(game, pid)
    t = E.get(game, tid)
    if p is None or t is None:
        return
    _remove(game, t.id)
    p.thing_ids.append(t.id)
    t.gone = ""


def take(game: GameState, tid: str) -> str:
    """The thing ``tid`` leaves its place (the player takes it); returns the place it was in ('' if none)."""
    return _remove(game, E.current_id(game, tid))


def lose(game: GameState, tid: str, why: str) -> None:
    """The thing ``tid`` is gone: in no place and not carried."""
    _remove(game, tid)
    if (t := E.get(game, tid)) is not None:
        t.gone = why


def sync(game: GameState) -> None:
    """The scene's notable objects are the things in its place."""
    if here(game) is not None:
        game.scene.notable_objects = [t.name for t in things(game, game.scene.place_id)]


def _noun(name: str) -> str:
    """The word a thing is named by in the story's events: the last word of its head ('the dead mic pack' → 'pack')."""
    h = head(name)
    return h[-1] if h else ""


def named_turn(game: GameState, t: Entity) -> int:
    """The last turn whose accepted events name the thing ``t`` (its noun, by any of its names); -1 if none does."""
    nouns = {n for n in (_noun(t.name), *(_noun(a) for a in t.aliases)) if n}
    if not nouns:
        return -1
    pattern = re.compile(
        r"\b(?:" + "|".join(re.escape(n) for n in nouns) + r")(?:e?s)?\b", re.IGNORECASE
    )
    return next((ev.turn for ev in reversed(game.ledger) if pattern.search(ev.description)), -1)


def _cap(game: GameState, pid: str) -> list[str]:
    """TASK-053.3: past ``PLACE_THINGS``, the thing dropped is the one least in play: not named in the events of the
    last ``PLAY_TURNS`` turns, then the one named longest ago, then the one listed least recently, then the one
    listed last (a new line before a kept one). Before, the thing listed least recently went: in a complete list every
    thing is listed this turn, so it was the list's first line (EXP-088's Thistle T32: the map case, kept by its id)."""
    p = place(game, pid)
    dropped: list[str] = []
    while p is not None and len(p.thing_ids) > PLACE_THINGS:
        kept = things(game, pid)
        turns = {t.id: named_turn(game, t) for t in kept}
        least = min(
            enumerate(kept),
            key=lambda it: (
                turns[it[1].id] > game.turn - PLAY_TURNS,
                turns[it[1].id],
                it[1].last_turn,
                -it[0],
            ),
        )[1]
        lose(game, least.id, f"not kept (more than {PLACE_THINGS} things in one place)")
        dropped.append(least.name)
    return dropped


# --- which thing a line names (TASK-044.1) ---------------------------------------------------------------------------

# where a thing's head ends: the first comma, dash or colon, then the first word that starts what is said about it
_HEAD_END = re.compile(r"[,;:(—–]| - ")  # noqa: RUF001 - the dashes a list line uses
_HEAD_STOP = re.compile(
    r"\s(?:of|on|in|at|from|with|beside|under|against|by|behind|above|below|near|inside|into|onto|over|to|for|"
    r"towards?|across|along|next|up|down|off|out|through|between|beneath|around|and|that|which|where|still|half|now|"
    r"left|set|lying|standing|propped|leaning|hung|hanging|spread|pushed|tucked)\s"
)
_HEAD_FILLER = frozenset(
    {
        "a",
        "an",
        "the",
        "one",
        "some",
        "his",
        "her",
        "its",
        "their",
        "your",
        "my",
        "our",
        "this",
        "that",
        "these",
        "those",
        "own",
    }
)
# a head with one of these names a thing beside the one of the same name
_ANOTHER = frozenset(("second", "another", "other", "third", "spare", "fresh", "new", "different"))
# a word this long or longer ending in a plain 's' is a plural ('packs'); 'gas', 'bus' are not
_PLURAL = 4


def head(name: str) -> list[str]:
    """The words that say what a thing is, before what is said about it: 'the dead mic pack, battery housing
    loose' → ['dead', 'mic', 'pack']; 'a letter from Leeds, opened' → ['letter']. Plurals are singular."""
    t = _HEAD_END.split((name or "").lower().replace("’", "'"))[0]  # noqa: RUF001 - the curly apostrophe
    t = _HEAD_STOP.split(f" {t} ")[0]
    words = [w for w in re.findall(r"[a-z0-9'-]+", t) if w not in _HEAD_FILLER]
    return [
        w[:-1] if len(w) >= _PLURAL and w.endswith("s") and not w.endswith(("ss", "'s")) else w
        for w in words
    ]


def _plain(word: str) -> str:
    """A head's word as two heads compare it: a possessive without its 's (TASK-061.1: 'the Hollow Court's writ' is
    'the Hollow Court writ')."""
    return word.removesuffix("'s")


def owner(name: str) -> str:
    """Whose a thing is by its head: the last word of its last possessive ('Choi Dabin's selfie stick' is 'dabin'),
    '' for none."""
    owned = [w for w in head(name) if w.endswith("'s")]
    return _plain(owned[-1]) if owned else ""


def same_thing(a: str, b: str) -> tuple[float, int]:
    """How alike two things' heads are: the share of their words (0 unless both end on the same word, and 0 when one
    says it is another of its kind), and the words of the shorter head. A possessive is the same word with or without
    its 's (TASK-061.1)."""
    x, y = [_plain(w) for w in head(a)], [_plain(w) for w in head(b)]
    if not x or not y or x[-1] != y[-1] or bool(_ANOTHER & set(x)) != bool(_ANOTHER & set(y)):
        return 0.0, 0
    sx, sy = set(x), set(y)
    return len(sx & sy) / len(sx | sy), min(len(sx), len(sy))


def far_alike(a: str, b: str, *, left_out: bool) -> bool:
    """TASK-061.2: a line names a thing far away, beyond the same head, when both heads end on the same word
    (``same_thing``) and name the same owner ('Dabin's selfie stick', 'Choi Dabin's selfie stick'); and, for a thing a
    list left out (``left_out``), when one head's words are all in the other's, two words or more ('Thistle's tiny
    ledger', 'Thistle's ledger'). Never for a thing in another place by its words alone: 'the deck plate' is not the
    other corridor's 'right-hand branch's deck plates' (TASK-061 step 0)."""
    if not same_thing(a, b)[0]:
        return False
    if (o := owner(a)) and o == owner(b):
        return True
    x, y = {_plain(w) for w in head(a)}, {_plain(w) for w in head(b)}
    return left_out and min(len(x), len(y)) >= HEAD_WORDS and (x <= y or y <= x)


def named(
    game: GameState,
    text: str,
    pid: str,
    *,
    left: str = "",
    taken: frozenset[str] | set[str] = frozenset(),
) -> Entity | None:
    """TASK-044.1: the one thing the id-less line ``text`` names, for the list of the place ``pid``, wherever it is:
    near (in ``pid``, carried, in the place ``left``, or a thing the card names that is nowhere yet) by ``NEAR_ALIKE``,
    far (in another place, or left out of a list) by the same head of ``HEAD_WORDS`` words or more, or the same owner,
    or for a thing left out the words of one head inside the other's (``far_alike``, TASK-061.2). None when no thing or
    two do (no wrong merge: a new thing). ``taken``: the things another line of the same list named."""
    found: list[Entity] = []
    for t in E.of_kind(game, EntityKind.ITEM):
        if t.id in taken:
            continue
        score, words = max(same_thing(n, text) for n in (t.name, *t.aliases))
        if not score:
            continue
        w = where(game, t.id)
        if w in (pid, CARRIED) or (left and w == left) or (w == GONE and not t.gone):
            if score >= NEAR_ALIKE and (words >= HEAD_WORDS or score >= 1.0):
                found.append(t)
        elif w != GONE or t.gone.startswith(_TAKEN_BACK):
            names = (t.name, *t.aliases)
            if (score >= 1.0 and words >= HEAD_WORDS) or any(
                far_alike(n, text, left_out=w == GONE) for n in names
            ):
                found.append(t)
    return found[0] if len(found) == 1 else None


def in_play(game: GameState, t: Entity) -> bool:
    """TASK-061.3: the thing ``t`` is in a place, or gone only because a list left it out or the cap dropped it: one a
    reworded name may take back. Not one the player carries, and not one the story ended or the player parted with
    (a coin spent is not the next coin)."""
    w = where(game, t.id)
    return w not in (CARRIED, GONE, "") or t.gone.startswith(_TAKEN_BACK)


def _merged(game: GameState, text: str, found: Entity) -> Entity:
    """The thing ``found`` that the line ``text`` names, the line registered first and merged into it at once: the id
    the line would have had resolves to ``found`` (a recorded game's later ids hold, as for TASK-043.1's places)."""
    E.merge(game, E.add(game, EntityKind.ITEM, text).id, found.id, keep_older=True)
    return found


def _here_or_carried(game: GameState, tid: str, pid: str) -> bool:
    return where(game, tid) in (pid, CARRIED)


def _free(game: GameState, text: str) -> Entity | None:
    """A thing of the registry that ``text`` names exactly and that is nowhere yet: in no place, not carried and not
    gone (one the card names, before the story puts it somewhere)."""
    tid = E.find(game, EntityKind.ITEM, text)
    t = E.get(game, tid) if tid else None
    return t if t is not None and not t.gone and where(game, t.id) == GONE else None


# --- what goes along on a move (TASK-053.4) --------------------------------------------------------------------------

# a verb of taking a thing along, and of putting it down again; only verbs whose object is the thing taken (EXP-086's
# and EXP-088's replays: 'lift' is also a noun, 'lifted floorboards' an adjective, 'shoulder-first' a manner)
_TAKES = re.compile(
    r"(?:tak(?:e|es|ing)|took|carr(?:y|ies|ied|ying)|grabs?|grabbed|leads?|leading|led|pockets?|pocketed|tucks?|"
    r"tucked|brings?|bringing|brought|mounts?|mounted|rides?|riding|rode)",
    re.IGNORECASE,
)
_PUTS = re.compile(
    r"(?:sets?|setting|puts?|putting|lays?|laying|laid|leaves?|leaving|left|drops?|dropped|ties?|tied|tethers?|"
    r"tethered|hangs?|hung|stows?|stowed|places?|placed|hands?|handed|gives?|gave|returns?|returned)",
    re.IGNORECASE,
)
_PICK = re.compile(
    r"(?:picks?|picked|picking)", re.IGNORECASE
)  # a verb of taking only with 'up' after it
# the words that may come between a verb and its object ('takes back the bill', 'sets down the cup')
_PARTICLES = frozenset(("up", "back", "out", "along", "away", "down", "off", "over"))
# a word that ends a verb's object before the thing is named ('takes the lip of the hatch')
_BREAKS = frozenset(
    [
        "of",
        "to",
        "at",
        "through",
        "by",
        "in",
        "on",
        "into",
        "onto",
        "from",
        "with",
        "past",
        "toward",
        "towards",
        "across",
        "along",
        "over",
        "under",
        "behind",
        "beside",
        "near",
        "for",
        "off",
        "around",
        "round",
        "above",
        "below",
        "against",
        "between",
        "before",
        "after",
        "as",
        "while",
        "and",
        "or",
        "but",
        "then",
        "so",
        "that",
        "which",
        "who",
        "whose",
        "where",
        "when",
        "up",
        "back",
        "out",
        "down",
        "away",
        "again",
        "still",
        "inside",
        "outside",
    ]
)
# what may follow the thing's noun when it is the object's last word ('takes the speaker by its handle', 'takes back
# the bill she had set'; not 'mounts the grey mare', whose last word is 'mare', nor 'the stack of letters')
_ENDS = (_BREAKS - {"of"}) | frozenset(
    [
        "she",
        "he",
        "they",
        "it",
        "her",
        "his",
        "their",
        "him",
        "them",
        "its",
        "this",
        "these",
        "those",
        "here",
        "there",
        "now",
    ]
)
# what makes a clause not an act: a negation, or a modal or 'to' before the verb ('will bring the mare back')
_NOT_DONE = frozenset(
    [
        "not",
        "never",
        "no",
        "nobody",
        "nothing",
        "none",
        "without",
        "refuse",
        "refuses",
        "will",
        "would",
        "could",
        "should",
        "might",
        "may",
        "must",
        "can",
        "cannot",
        "to",
        "want",
        "wants",
        "mean",
        "means",
        "offer",
        "offers",
        "ask",
        "asks",
        "tell",
        "tells",
        "say",
        "says",
        "plan",
        "plans",
        "try",
        "tries",
        "about",
        "if",
    ]
)
_TOKEN = re.compile(r"[\w'’-]+|[^\w\s]")  # noqa: RUF001 - the curly apostrophe
_CLAUSE = re.compile(r"(?<=[.;!?])\s+|\s+[—–]\s+|,\s+(?:and|then|but)\s+|\s+(?:and then|then)\s+")  # noqa: RUF001
# the words of a verb's object before the thing's noun, at most ('takes the small Bluetooth speaker')
OBJECT_WORDS = 4
# the events of this many last turns are read for what was taken (the move's turn included)
ALONG_TURNS = 3


def _acts_on(clause: str, verbs: re.Pattern[str], noun: re.Pattern[str]) -> bool:
    """The clause does ``verbs`` to the thing ``noun`` names, as the verb's object: the noun is the last word of the
    words after the verb (a particle, then at most ``OBJECT_WORDS`` words, none a preposition or a conjunction), and no
    negation, modal or 'to' comes in the words before the verb."""
    words = _TOKEN.findall(clause)
    low = [w.lower().replace("’", "'") for w in words]  # noqa: RUF001 - the curly apostrophe
    for i, w in enumerate(low):
        if verbs.fullmatch(w):
            j = i + 1
        elif verbs is _TAKES and _PICK.fullmatch(w) and i + 1 < len(low) and low[i + 1] == "up":
            j = i + 2
        else:
            continue
        if _NOT_DONE & set(low[max(0, i - 4) : i]) or any(
            x.endswith("n't") for x in low[max(0, i - 4) : i]
        ):
            continue
        while j < len(low) and low[j] in _PARTICLES:
            j += 1
        for k in range(j, min(j + OBJECT_WORDS + 1, len(low))):
            if noun.fullmatch(low[k]):
                nxt = low[k + 1] if k + 1 < len(low) else ""
                if not nxt or not nxt[0].isalnum() or nxt in _ENDS:
                    return True
                break
            if not low[k][0].isalnum() or low[k] in _BREAKS:
                break
    return False


def taken_along(game: GameState, left: str, with_scene: set[str]) -> dict[str, str]:
    """TASK-053.4: the things of the place ``left`` that someone moving with the scene took along: an accepted event of
    the last ``ALONG_TURNS`` turns, played in ``left``, whose actors are all in ``with_scene`` takes, carries, leads or
    rides the thing, and
    no later one of them puts it down (EXP-088's SOLSTICE T16: 'Dabin takes the speaker by its handle and gets out
    first'; EXP-086's Thistle T30: 'Mira mounts the saddled grey mare'). Returns {thing id: the event's id}. The engine
    keeps no one's holdings but the player's: a thing taken along goes to the place the scene moves to."""
    out: dict[str, str] = {}
    events = [
        ev
        for ev in game.ledger
        if ev.turn > game.turn - ALONG_TURNS
        and ev.place_id == left  # taken there: an event of an earlier stay is not taken again
        and ev.actor_ids
        and set(ev.actor_ids) <= with_scene
    ]
    for t in things(game, left):
        nouns = {n for n in (_noun(t.name), *(_noun(a) for a in t.aliases)) if n}
        if not nouns:
            continue
        noun = re.compile(
            "(?:" + "|".join(re.escape(n) for n in nouns) + ")(?:e?s)?", re.IGNORECASE
        )
        taken = ""
        for ev in events:
            for clause in _CLAUSE.split(ev.description):
                if _acts_on(clause, _TAKES, noun):
                    taken = ev.id
                elif taken and _acts_on(clause, _PUTS, noun):
                    taken = ""
        if taken:
            out[t.id] = taken
    return out


def go_along(game: GameState, along: dict[str, str], left: str) -> list[str]:
    """The things ``along`` (``taken_along``) that are still in the place ``left`` go to the scene's place. Returns
    the change notes."""
    notes = []
    for tid, ev in along.items():
        if where(game, tid) == left and here(game) is not None and game.scene.place_id != left:
            put(game, tid, game.scene.place_id)
            notes.append(
                f"came along from {E.label(game, left)}: {E.name(game, tid)} [{tid}] ({ev})"
            )
    if notes:
        _cap(game, game.scene.place_id)
        sync(game)
    return notes


def set_things(
    game: GameState,
    lines: list[str],
    *,
    arriving: bool = False,
    put_down: frozenset[str] | set[str] = frozenset(),
    left: str = "",
    along: frozenset[str] | set[str] = frozenset(),
) -> list[str]:
    """The adjudicator's complete list of what is in the scene's place now. A line with a thing's id keeps that thing
    (its new wording replaces the old); one with no id is the thing here it names exactly, else the one thing it names
    wherever it is (``named``, TASK-044.1), else a new thing. A thing
    here that the list leaves out is gone. ``arriving``: the scene entered the place this turn and the list was written
    before its things were shown, so nothing stored is dropped and the list only adds. ``put_down``: the carried items
    the player parts with this turn (``player_loses``); one of them listed here is put down here. A carried item listed
    and not parted with stays carried. ``left``: the place the scene left this turn; a thing of it in the list stays
    there, unless it is one of ``along``, the things taken along on the move (TASK-053.4). Returns the change notes."""
    p = here(game)
    if p is None:
        return []
    before = list(p.thing_ids)
    kept: list[str] = []
    notes: list[str] = []
    carried = {i.id for i in game.inventory}
    listed: list[str] = []  # TASK-040.2: what an arrival's list names, as the scene has it now
    for raw in dict.fromkeys(line.strip() for line in split_lines(lines) if line.strip()):
        tid, text = split_id(raw)
        tid = E.current_id(game, tid) if tid else ""
        t = E.get(game, tid) if tid else None
        if t is not None and t.kind != EntityKind.ITEM:
            t, tid = None, ""
        if t is None and not text:
            continue  # an id nothing has, and no name (TASK-043.2: an id is never a thing's name)
        if t is None:
            # no id, or an id nothing has: the thing here it names exactly, else a new one
            match = next((x for x in things(game, p.id) if E.key(x.name) == E.key(text)), None)
            if match is None and arriving:
                # written before what was left here was shown: a line alike a stored thing is that thing imagined
                # anew, and the stored state stands (EXP-075: alike pairs on most folded returns)
                alike = next(
                    (x for x in things(game, p.id) if same_item(x.name, text) >= ALIKE), None
                )
                if alike is not None:
                    notes.append(f"kept as it was left: {alike.name} [{alike.id}] (not '{text}')")
                    if alike.id not in listed:
                        listed.append(alike.id)
                    continue
            # TASK-044.1: else the one thing it names wherever it is (reworded, or moved), else a new one
            t = match or _free(game, text)
            if t is None and (found := named(game, text, p.id, left=left, taken=set(kept))):
                t = _merged(game, text, found)
            t = t or E.add(game, EntityKind.ITEM, text)
            tid = t.id
            if t.gone:
                notes.append(f"listed again: {text} [{tid}] (was {t.gone})")
        if tid in carried and tid not in put_down:
            notes.append(f"kept carried, not listed here: {t.name} [{tid}]")
            continue
        if arriving and tid not in listed:
            listed.append(tid)
        if left and where(game, tid) == left and tid not in along:
            # the list of the place the scene moves to, carrying a thing of the place it left: the thing stays
            # where it is (EXP-075: the galley doorway listed from the junction)
            notes.append(f"left where it is: {t.name} [{tid}] in {E.label(game, left)}")
            continue
        if text and text != t.name:
            t.name = " ".join(text.split())
        E.touch(game, tid)
        was = where(game, tid)
        if was not in (p.id, CARRIED, GONE, ""):
            notes.append(f"moved here from {E.label(game, was)}: {t.name} [{tid}]")
        elif was == CARRIED:
            notes.append(f"put down here: {t.name} [{tid}]")
        if tid not in kept:
            kept.append(tid)
    if arriving:
        added = [t for t in kept if t not in before]
        room = max(PLACE_THINGS - len(before), 0)
        if over := added[room:]:  # the cap takes what the list adds, never what was left here
            notes.append(
                f"not kept (over {PLACE_THINGS}): {'; '.join(E.name(game, t) for t in over)}"
            )
            for tid in over:
                if where(game, tid) == GONE:
                    lose(game, tid, f"not kept (more than {PLACE_THINGS} things in one place)")
        kept = [*before, *added[:room]]
    for tid in before:
        if tid not in kept:
            lose(game, tid, f"left out of the place's list at turn {game.turn}")
    for tid in kept:
        _remove(game, tid)
        if (t := E.get(game, tid)) is not None:
            t.gone = ""
    p.thing_ids = kept
    if arriving:
        p.listed_ids = listed
    if dropped := _cap(game, p.id):
        notes.append(f"not kept (over {PLACE_THINGS}): {'; '.join(dropped)}")
    sync(game)
    return notes


def fresh(game: GameState) -> set[str]:
    """TASK-040.2: on the turn the scene arrived in its place, the things the adjudicator's list named there: the scene
    has them as they are now, so the time away leaves them alone."""
    p = here(game)
    return set(p.listed_ids) if p is not None and p.arrived_turn == game.turn else set()


def left_as_was(game: GameState) -> list[Entity]:
    """TASK-040.2: the things of the scene's place as they were left, for the time away: all but ``fresh``."""
    p = here(game)
    if p is None:
        return []
    now = fresh(game)
    return [t for t in things(game, p.id) if t.id not in now]


def time_changes(
    game: GameState,
    changes: list[TimeChange],
    *,
    long_step: bool = False,
    held_before: frozenset[str] | set[str] = frozenset(),
    place_things: bool = False,
) -> list[str]:
    """TASK-040: what time or the player's action did to things, each by its id with a reason; returns the notes.

    A thing of the scene's place changes only when ``place_things`` (the time-away stage, on a return); a carried
    thing on a step of an hour or more (``long_step``), or when the player held it before this beat (``held_before``:
    a thing the stated action cannot be done holding). ``now`` is the thing as it is now (it keeps its id); empty, it is
    gone, to the listed place ``to`` if one is given (TASK-040.3), else with the reason. Every other change is noted
    as not taken, and a thing not named is kept as it is."""
    notes: list[str] = []
    for tc in changes:
        tid = E.current_id(game, (tc.id or "").strip().strip("[]").lower())
        t = E.get(game, tid) if tid else None
        why = " ".join(tc.reason.split())
        now = " ".join(split_id(tc.now)[1].split()) if tc.now.strip() else ""
        if now.strip(" .()").lower() in _GONE_WORDS:
            now = ""  # a gone thing written as a word (the stage's answers: 'empty')
        if t is None or t.kind != EntityKind.ITEM:
            notes.append(f"time change not taken (no such thing): {tc.id}")
            continue
        if not why:
            notes.append(f"time change not taken (no reason): {t.name} [{tid}]")
            continue
        was = where(game, tid)
        if was == CARRIED:
            if not (long_step or tid in held_before):
                notes.append(f"time change not taken (not held, no long step): {t.name} [{tid}]")
                continue
            item = find_item(game.inventory, tid)
            if item is None:
                continue
            if now:
                if note := carry(
                    game,
                    CarriedItem(id=item.id, name=now, state=item.state, concealed=item.concealed),
                ):
                    notes.append(f"{note} ({why})")
                continue
            game.inventory.remove(item)
            notes.append(_gone(game, tid, t.name, tc.to, why))
            continue
        if was != game.scene.place_id or not was:
            notes.append(f"time change not taken (not here or carried): {t.name} [{tid}]")
            continue
        if not place_things:
            notes.append(
                f"time change not taken (a place's things change by time on a return): {t.name} [{tid}]"
            )
            continue
        if tid in fresh(game):
            notes.append(f"time change not taken (the scene has it as it is now): {t.name} [{tid}]")
            continue
        if now:
            if now != t.name:
                notes.append(f"changed by time: {t.name} → {now} [{tid}] ({why})")
                t.name = now
                E.touch(game, tid)
            continue
        notes.append(_gone(game, tid, t.name, tc.to, why))
    sync(game)
    return notes


def _gone(game: GameState, tid: str, name: str, to: str, why: str) -> str:
    """The thing ``tid`` leaves where it is: to the listed place ``to`` (TASK-040.3), else gone with the reason."""
    dest = E.current_id(game, (to or "").strip().strip("[]").lower()) if to.strip() else ""
    if dest and dest != game.scene.place_id and place(game, dest) is not None:
        put(game, tid, dest)
        return f"gone to {E.label(game, dest)}: {name} [{tid}] ({why})"
    lose(game, tid, why)
    return f"gone: {name} [{tid}] ({why})"


def add_things(game: GameState, pid: str, lines: list[str]) -> None:
    """Things in the place ``pid`` that no list named before (an opening's, a chapter's, an old save's scene). A line
    keeps the thing whose id it carries, or the one it names (TASK-044.3, by the match of ``set_things``); that thing
    comes here, unless the player carries it."""
    p = place(game, pid)
    if p is None:
        return
    listed: set[str] = set()
    for raw in dict.fromkeys(line.strip() for line in split_lines(lines) if line.strip()):
        tid, text = split_id(raw)
        t = E.get(game, E.current_id(game, tid)) if tid else None
        if t is not None and t.kind != EntityKind.ITEM:
            t = None
        if t is None and not text:
            continue
        if t is None and any(E.key(x.name) == E.key(text) for x in things(game, pid)):
            continue
        if t is not None and text and not _here_or_carried(game, t.id, pid):
            t = _merged(
                game, text, t
            )  # a line that made a new thing before TASK-044.3: its id holds
        if t is None:
            t = _free(game, text)
            if t is None and (found := named(game, text, pid, taken=listed)):
                t = _merged(game, text, found)
        if t is None:
            t = E.add(game, EntityKind.ITEM, text)
            p.thing_ids.append(t.id)
        else:
            if text and E.key(text) != E.key(t.name):
                t.name = " ".join(text.split())
            E.touch(game, t.id)
            if where(game, t.id) != CARRIED and t.id not in p.thing_ids:
                put(game, t.id, pid)
        listed.add(t.id)
    _cap(game, pid)


# --- links (TASK-037.5) ----------------------------------------------------------------------------------------------


def related(game: GameState, a: str, b: str) -> bool:
    """A place and one of its parts (or its parent): they need no link of their own."""
    pa, pb = place(game, a), place(game, b)
    return bool(pa and pb and (pa.parent_id == pb.id or pb.parent_id == pa.id))


def link(game: GameState, a: str, b: str, *, state: LinkState | None = None, how: str = "") -> str:
    """Link the places ``a`` and ``b`` both ways, merged with what is known: a new link is added, a known one keeps
    its state unless ``state`` is given, and its ``how`` unless a new one is. Returns a change note ('' if none)."""
    pa, pb = place(game, a), place(game, b)
    if pa is None or pb is None or pa.id == pb.id:
        return ""
    changed = False
    for x, y in ((pa, pb), (pb, pa)):
        known = next((lk for lk in x.links if lk.to == y.id), None)
        if known is None:
            x.links.append(PlaceLink(to=y.id, state=state or LinkState.OPEN, how=how.strip()))
            changed = True
        else:
            if state is not None and known.state != state:
                known.state, changed = state, True
            if how.strip() and known.how != how.strip():
                known.how, changed = how.strip(), True
    if not changed:
        return ""
    lk = next(lk for lk in pa.links if lk.to == pb.id)
    return f"link: {pa.name} [{pa.id}] ↔ {pb.name} [{pb.id}] ({lk.state}{', ' + lk.how if lk.how else ''})"


def set_parent(game: GameState, pid: str, parent: str) -> str:
    """The place ``pid`` is part of ``parent`` (the galley is on Deck 2); a parent of its own parent is refused."""
    p, q = place(game, pid), place(game, parent)
    if p is None or q is None or q.id in {p.id, p.parent_id}:
        return ""
    up, seen = q, set()
    while up is not None and up.id not in seen:
        if up.id == p.id:
            return ""  # a loop
        seen.add(up.id)
        up = place(game, up.parent_id)
    p.parent_id = q.id
    return f"{p.name} [{p.id}] is in {q.name} [{q.id}]"


def enter(game: GameState, pid: str, came_from: str) -> list[str]:
    """The scene is now in ``pid``, from ``came_from``: a new place is linked from the one the scene was in, unless
    one is a part of the other (TASK-037.5); a known place that was not linked is linked too, and the move noted
    (a move need not follow a link: the first games show how often it does not)."""
    notes = []
    if came_from and pid != came_from and not related(game, pid, came_from):
        a = place(game, came_from)
        if a is not None and not any(lk.to == pid for lk in a.links):
            p = place(game, pid)
            if p is not None and p.visited_turn >= 0:
                notes.append(
                    f"moved along no known link: {E.label(game, came_from)} → {E.label(game, pid)}"
                )
            if note := link(game, came_from, pid):
                notes.append(note)
    return notes


def arrive(game: GameState, pid: str, *, entering: bool = True) -> int:
    """Mark the place visited this turn; returns the turn it was last visited before (-1: never). ``entering``: the
    scene comes into it this turn, so the turn it was last played before is kept for the planners."""
    p = place(game, pid)
    if p is None:
        return -1
    last = p.visited_turn
    if entering:
        p.previous_visit = last
        p.arrived_turn = game.turn
        p.away_minutes = -1  # set by ``came_back`` once the clock has taken the arrival's step
    p.visited_turn = game.turn
    return last


def leave(game: GameState, pid: str) -> None:
    """TASK-040.1: the scene leaves ``pid`` this turn; the clock's minute is kept, for the time away on a return."""
    if (p := place(game, pid)) is not None:
        p.left_minute = SC.now(SC.of(game))


def came_back(game: GameState) -> None:
    """TASK-040.1: on the arrival turn, after the clock's step (a skip on the way back is time away too), the time
    the scene's place was left is fixed: it does not grow while the scene stays."""
    p = here(game)
    if p is not None and p.arrived_turn == game.turn and p.left_minute >= 0:
        p.away_minutes = SC.now(SC.of(game)) - p.left_minute


# --- views (TASK-037.6): every view takes a viewer ------------------------------------------------------------------


title = E.title


def leads_to(game: GameState, pid: str, viewer: str | None = None) -> str:
    """'Deck 2 corridor [p5]; the inner hatch to Deck 7 [p7] (blocked)': the ways out of a place. A planner (no viewer)
    sees ids and hidden ways; a viewer sees names, and no hidden way."""
    p = place(game, pid)
    if p is None:
        return ""
    out = []
    for lk in p.links:
        q = place(game, lk.to)
        if q is None or (viewer is not None and lk.state == LinkState.HIDDEN):
            continue
        name = (E.label(game, q.id) if viewer is None else q.name) + (
            f" by {lk.how}" if lk.how else ""
        )
        out.append(name + ("" if lk.state == LinkState.OPEN else f" ({lk.state})"))
    parts = [q for q in E.of_kind(game, EntityKind.PLACE) if q.parent_id == p.id]
    if parts:
        out.append(
            "inside: "
            + ", ".join(E.label(game, q.id) if viewer is None else q.name for q in parts[:8])
        )
    if (up := place(game, p.parent_id)) is not None:
        out.append("part of " + (E.label(game, up.id) if viewer is None else up.name))
    return "; ".join(out)


def planner_place(game: GameState) -> str:
    """The planners' lines on the scene's place (TASK-037.6): where it is, when it was last played (on a return), its
    ways, and its private note."""
    p = here(game)
    if p is None:
        return ""
    up = place(game, p.parent_id)
    lines = [E.label(game, p.id) + (f", in {E.label(game, up.id)}" if up is not None else "")]
    if 0 <= p.previous_visit < game.turn:
        left = f", left {T.span_words(p.away_minutes)} ago" if p.away_minutes > 0 else ""
        lines.append(
            f"Back here: last played at turn {p.previous_visit}{left}; what was left here is listed below"
        )
    if ways := leads_to(game, p.id):
        lines.append(f"Leads to: {ways}")
    if p.note:
        lines.append(f"Note (private): {p.note}")
    return "\n".join(lines)


def thing_line(t: Entity, *, with_id: bool) -> str:
    return f"[{t.id}] {t.name}" if with_id else t.name


def _name(game: GameState, cid: str) -> str:
    return next((c.name for c in cast(game) if c.id == cid), cid)


def left_here(game: GameState) -> list[str]:
    """The characters last seen in the scene's place who are not in the scene now (TASK-037.7), for the planners."""
    present = set(game.scene.present_character_ids)
    return [
        f"{_name(game, cid)} ({cid})"
        for cid, pid in game.last_seen.items()
        if pid == game.scene.place_id and cid not in present
    ]


def elsewhere(game: GameState) -> list[str]:
    """The characters not in the scene, with where they were last seen, for the planners."""
    present = set(game.scene.present_character_ids)
    return [
        f"{_name(game, cid)} ({cid}): {title(game, pid)}"
        for cid, pid in game.last_seen.items()
        if pid
        and pid != game.scene.place_id
        and cid not in present
        and place(game, pid) is not None
    ]


# --- the card's layout (TASK-037.4) ----------------------------------------------------------------------------------


def seed_layout(game: GameState) -> list[str]:
    """The places the card lays out, into the registry: each with what the card says is there (its description)
    and its private note, the place it is part of, and the card's ways between them; the opening scene's place goes
    in the place the card opens in. Nothing for a card that states no layout. Returns the change notes."""
    a = game.base.analysis
    layout = a.layout if a else None
    if layout is None or not layout.places:
        return []
    notes = []
    ids: dict[str, str] = {}
    for lp in layout.places:
        pid = E.find(game, EntityKind.PLACE, lp.name)
        if pid is None:
            pid = E.add(game, EntityKind.PLACE, lp.name, source=EntitySource.CARD).id
            notes.append(f"layout: {lp.name} [{pid}]")
        e = E.get(game, pid)
        if e is not None:
            e.description = e.description or lp.contents.strip()
            e.note = lp.note.strip()
        ids[E.key(lp.name)] = pid
    for lp in layout.places:
        pid = ids[E.key(lp.name)]
        if lp.inside.strip() and (up := ids.get(E.key(lp.inside))):
            set_parent(game, pid, up)
        for w in lp.ways:
            if (to := ids.get(E.key(w.to))) and not related(game, pid, to):
                link(game, pid, to, how=w.how)
    here_id = game.scene.place_id
    if (opening := ids.get(E.key(layout.opening_in))) and here_id and here_id != opening:
        p = place(game, here_id)
        if p is not None and not p.parent_id:
            set_parent(game, here_id, opening)
    if here_id:
        E.set_place(game, here_id)  # its title names its parent, whichever way it got one
    return notes


def layout_section(game: GameState) -> str:
    """The card's layout for the planners (TASK-037.6), the same on every call of a game: each place with its id,
    what it is part of, what the card says is there, its ways and its private note; then the rulings made at
    ingestion where the card leaves it open (TASK-037.8). '' on a card without one."""
    a = game.base.analysis
    layout = a.layout if a else None
    if layout is None or not layout.places:
        return ""
    lines = []
    for lp in layout.places:
        pid = E.find(game, EntityKind.PLACE, lp.name)
        e = E.get(game, pid) if pid else None
        if e is None:
            continue
        head = f"- [{e.id}] {lp.name}" + (f", in {lp.inside}" if lp.inside.strip() else "")
        body = f": {lp.contents.strip()}" if lp.contents.strip() else ""
        ways = "; ".join(w.to + (f" by {w.how}" if w.how.strip() else "") for w in lp.ways)
        lines.append(
            head
            + body
            + (f" Ways: {ways}." if ways else "")
            + (f" (Private: {lp.note.strip()})" if lp.note.strip() else "")
        )
    if lines and layout.rulings:  # TASK-037.8
        lines.append(
            "Settled once for this card where it leaves the layout open (not the card's words; hold to these over "
            "anything earlier turns said):"
        )
        lines += [f"- {r.ruling}" for r in layout.rulings]
    return "\n".join(lines)


def ensure_things(game: GameState) -> None:
    """A save from before places kept their things: the scene's notable objects become the things of its place.
    Does nothing for a game whose place has its things, or that has nothing listed."""
    p = here(game)
    if p is None or p.thing_ids or not game.scene.notable_objects:
        return
    if any(q.thing_ids for q in E.of_kind(game, EntityKind.PLACE)):
        return
    add_things(game, p.id, game.scene.notable_objects)
    if p.visited_turn < 0:
        p.visited_turn = game.turn
    sync(game)
