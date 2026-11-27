"""The chat mode's book (TASK-048): entries about the people, places, things and groups of a chat game, kept by the
keeper after each reply (``keeper``), and the choice of what the writer is shown of them.

An entry is what a player keeps by hand in a SillyTavern lorebook: a name and the other names it goes by, a kind, a
paragraph in plain prose, and two lines that are replaced instead of appended to (where it was left, what has changed
lately). Around it, never shown to the writer: the turns it was seen on, the turn it was last written, and the
player's flags (pinned, locked, deleted). An entry without a paragraph is a stub and costs nothing.

What the writer is shown is chosen in code, by presence (RES-014.F8): pinned entries, then those the keeper last saw
in the scene, then those named in the player's message or the two messages before it. Two places hold them
(RES-014.F6): the chapter's **core**, chosen at a cut from the entries most present in the history the request keeps
and frozen until the next cut, goes in SillyTavern's World Info (before) marker, inside the cached prefix; the
**newcomers** (chosen, and not in the core as it was frozen) go in at depth 3.
"""

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

from pydantic import Field

from agentic_tavern.models import BaseModel

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

KINDS = ("person", "place", "thing", "group")
STATUSES = ("in play", "away", "gone")
CHARS_PER_TOKEN = 3.6  # as ``prompt.CHARS_PER_TOKEN``: the cap's estimate
MIN_QUOTE_WORDS = 3  # a quoted span this long in an entry must be found in the chat
# words that are never a name of their own: as an alias they would name every message (seen on the canary: "he")
NOT_NAMES = frozenset(
    [
        "i",
        "me",
        "my",
        "you",
        "your",
        "he",
        "him",
        "his",
        "she",
        "her",
        "hers",
        "it",
        "its",
        "we",
        "us",
        "our",
        "they",
        "them",
        "their",
        "this",
        "that",
        "these",
        "those",
        "here",
        "there",
        "someone",
        "something",
        "somebody",
        "everyone",
        "man",
        "woman",
        "boy",
        "girl",
        "person",
        "thing",
        "place",
    ]
)


class BookEntry(BaseModel):
    """One entry of the book."""

    id: int
    name: str
    aliases: list[str] = []
    kind: str = "person"
    about: str = ""  # the paragraph; empty: a stub, never sent
    where: str = ""  # where it was left
    lately: str = ""  # what has changed lately
    status: str = "in play"
    card: bool = False  # the card's own character: the entry holds what play changed
    first_turn: int = 0
    seen: list[int] = []  # the turns the keeper saw it in the scene
    written: int = 0  # the turn its text last changed
    rev: int = 0  # bumped whenever what the writer would be shown changes
    pinned: bool = False  # the player's: always sent
    locked: bool = False  # the player's: the keeper does not change its text
    deleted: bool = False  # the player's: never sent, and the keeper does not bring it back

    def names(self) -> list[str]:
        return [self.name, *self.aliases]

    def text(self) -> str:
        """The entry as the writer reads it: plain prose, no ids."""
        head = self.name + (f" (also: {', '.join(self.aliases)})" if self.aliases else "")
        lines = [f"{head}: {self.about.strip()}"]
        if self.where.strip() and self.kind != "place":
            lines.append(f"Last seen: {self.where.strip()}")
        if self.lately.strip():
            lines.append(f"Lately: {self.lately.strip()}")
        return "\n".join(lines)

    def tokens(self) -> int:
        return int(len(self.text()) / CHARS_PER_TOKEN) + 1


class Core(BaseModel):
    """The core block as frozen at the cut ``cut`` (the chat's oldest messages left out then): the entries in it, the
    revision of each it was written from, and its text."""

    cut: int = 0
    ids: list[int] = []
    revs: list[int] = []
    text: str = ""

    def holds(self, entry: BookEntry) -> bool:
        """Whether the core carries ``entry`` as it is now."""
        return any(
            i == entry.id and r == entry.rev for i, r in zip(self.ids, self.revs, strict=True)
        )


class Book(BaseModel):
    """A chat game's book."""

    entries: list[BookEntry] = []
    present: list[int] = []  # the entries the keeper last saw in the scene
    kept_to: int = -1  # the last turn the keeper has read (0: the greeting)
    core: Core | None = None  # the core block of the last request
    next_id: int = 1

    def get(self, entry_id: int) -> BookEntry | None:
        return next((e for e in self.entries if e.id == entry_id), None)

    def find(self, name: str) -> BookEntry | None:
        """The entry ``name`` is a name of (deleted ones too, so a deleted entry is not made again)."""
        key = norm(name)
        if not key:
            return None
        return next((e for e in self.entries if key in {norm(n) for n in e.names()}), None)

    def live(self) -> list[BookEntry]:
        """The entries that can be sent: not deleted, and written."""
        return [e for e in self.entries if not e.deleted and e.about.strip()]

    def new_entry(self, name: str, turn: int) -> BookEntry:
        entry = BookEntry(id=self.next_id, name=name.strip(), first_turn=turn)
        self.next_id += 1
        self.entries.append(entry)
        return entry


_ARTICLE = re.compile(r"^(the|a|an)\s+")
_NON_WORD = re.compile(r"[^\w\s]")
_SPACE = re.compile(r"\s+")


def norm(name: str) -> str:
    """A name as names are compared: case, punctuation, a leading article and spacing ignored."""
    s = _SPACE.sub(" ", _NON_WORD.sub(" ", name.casefold())).strip()
    return _ARTICLE.sub("", s)


_TYPOGRAPHIC = str.maketrans(
    {chr(0x201C): '"', chr(0x201D): '"', chr(0x2018): "'", chr(0x2019): "'"}
)


def _flat(text: str) -> str:
    text = text.translate(_TYPOGRAPHIC)
    return _SPACE.sub(" ", text.casefold()).strip()


_QUOTE = re.compile(r'"([^"]+)"')


def unfound_quotes(text: str, source: str) -> list[str]:
    """The quoted spans of ``text`` (of ``MIN_QUOTE_WORDS`` words or more) that are not in ``source``."""
    flat_source = _flat(source)
    out = []
    for q in _QUOTE.findall(_flat(text)):
        span = q.strip(" .,!?;:")
        if len(span.split()) >= MIN_QUOTE_WORDS and span not in flat_source:
            out.append(q)
    return out


def named_in(book: Book, texts: Iterable[str]) -> list[BookEntry]:
    """The live entries named, by name or alias as whole words, in ``texts`` (in the book's order)."""
    hay = " " + norm(" ".join(texts)) + " "
    return [
        e for e in book.live() if any(f" {k} " in hay for k in {norm(n) for n in e.names()} if k)
    ]


def first_named(entry: BookEntry, lines: Iterable[tuple[int, str]]) -> int | None:
    """The first turn of ``lines`` (turn, text) that names ``entry`` by name or alias as whole words. Only names of
    two words or more, or one capitalised word, count: "the grey" or "the blank" alone would match a colour or a
    "blank chart" long before the thing is met."""
    keys = {
        k
        for n in entry.names()
        if (k := norm(n)) and (" " in k or _ARTICLE.sub("", n.strip())[:1].isupper())
    }
    for turn, text in lines:
        hay = " " + norm(text) + " "
        if any(f" {k} " in hay for k in keys):
            return turn
    return None


def _fill(entries: Iterable[BookEntry], budget: int) -> list[BookEntry]:
    out: list[BookEntry] = []
    used = 0
    for e in entries:
        if e in out:
            continue
        cost = e.tokens()
        if used + cost > budget:
            continue
        out.append(e)
        used += cost
    return out


def chosen(book: Book, turn: int, recent: Sequence[str], budget: int) -> list[BookEntry]:
    """TASK-048.3: what the writer is shown for turn ``turn``, by presence, to ``budget`` tokens: pinned entries,
    then those the keeper last saw in the scene, then those named in ``recent`` (the player's message and the two
    before it). An entry first seen in the last exchange is left out: its introduction is in the prompt."""
    live = {e.id: e for e in book.live()}
    pinned = [e for e in live.values() if e.pinned]
    present = [live[i] for i in book.present if i in live]
    named = named_in(book, recent)
    fresh = [e for e in (*present, *named) if e.first_turn >= turn - 1 and not e.pinned]
    order = [e for e in (*pinned, *present, *named) if e not in fresh]
    return _fill(order, budget)


def core_for(book: Book, cut: int, since_turn: int, budget: int) -> Core:
    """TASK-048.4: the core block for a request that keeps the chat from the turn ``since_turn`` on (``cut``: the
    messages left out): the pinned entries, then the entries seen most often since then (the most recently seen
    first on a tie), to ``budget`` tokens."""
    if not budget:
        return Core(cut=cut)
    live = book.live()

    def score(e: BookEntry) -> tuple[int, int]:
        seen = [t for t in e.seen if t >= since_turn]
        return (len(seen), max(seen, default=-1))

    ranked = sorted((e for e in live if score(e)[0] and not e.pinned), key=score, reverse=True)
    picked = _fill([*(e for e in live if e.pinned), *ranked], budget)
    return Core(
        cut=cut,
        ids=[e.id for e in picked],
        revs=[e.rev for e in picked],
        text="\n\n".join(e.text() for e in picked),
    )


def newcomers(entries: Iterable[BookEntry], core: Core | None) -> list[BookEntry]:
    """TASK-048.5: the chosen entries the core does not carry as they are now."""
    return [e for e in entries if core is None or not core.holds(e)]


def block(entries: Iterable[BookEntry]) -> str:
    """Entries as one block of text."""
    return "\n\n".join(e.text() for e in entries)


# --- the keeper's answer, merged --------------------------------------------------------------------------------------


class KeptEntry(BaseModel):
    """One entry the keeper adds or changes."""

    name: str = Field(description="the name it is best known by in the story")
    kind: str = Field("person", description="person | place | thing | group")
    aliases: list[str] = Field(
        default_factory=list,
        description="other names, titles or descriptions the story uses for it (only ones actually used)",
    )
    about: str = Field(
        "",
        description="60 to 120 words of plain prose: who or what it is, looks and manner in a phrase, its ties to "
        "the player and to others; what a character only claimed is written as their claim. Empty: unchanged",
    )
    where: str = Field(
        "", description="one line: where it was left, or who has it. Empty: unchanged"
    )
    lately: str = Field(
        "", description="one line: what has changed about it lately. Empty: unchanged"
    )
    status: str = Field(
        "",
        description='"in play" | "away" (left the scene for a while) | "gone" (dead, destroyed or '
        'gone for good) | "" (unchanged)',
    )


class KeeperAnswer(BaseModel):
    """The keeper's answer for the exchanges it read."""

    present: list[str] = Field(
        default_factory=list,
        description="the names of everyone and everything in the scene at the end of the last reply (not the player)",
    )
    entries: list[KeptEntry] = Field(
        default_factory=list,
        description="only the entries to add or change; none if nothing new was established",
    )


class Same(BaseModel):
    """Two entries the story has shown to be one."""

    keep: str = Field(description="the name of the entry to keep")
    drop: str = Field(
        description="the name of the entry that is the same one, to be joined into it"
    )


class ReviewAnswer(BaseModel):
    """The review's answer: corrections to existing entries, and entries to join."""

    entries: list[KeptEntry] = Field(
        default_factory=list,
        description="only existing entries (by their name in the book) whose lines are wrong or out of date, "
        "with the corrected fields; none if all are right",
    )
    same: list[Same] = Field(
        default_factory=list, description="pairs of entries the story has shown to be the same one"
    )


@dataclass
class Merge:
    """What a keeper's answer changed, as readable lines."""

    added: list[str]
    changed: list[str]
    refused: list[str]
    present: list[str]


def merge(
    book: Book,
    answer: KeeperAnswer,
    turn: int,
    source: str,
    *,
    player: Sequence[str] = (),
    card_name: str = "",
    lines: Sequence[tuple[int, str]] = (),
    review: bool = False,
) -> Merge:
    """TASK-048.2: fold the keeper's ``answer`` for the exchanges up to ``turn`` into ``book``. A name or alias joins
    an existing entry; a deleted entry stays deleted; a locked entry keeps its text; a field with a quote not found in
    ``source`` (the chat) is refused; the player (``player``: their names) is never an entry. A new entry's
    ``first_turn`` is the first turn of ``lines`` (the chat, as turn and text) that names it; a place has no
    "where". A review (``review``) changes existing entries only, and leaves the scene and ``kept_to`` as they
    were."""
    out = Merge([], [], [], [])
    players = {norm(n) for n in player if norm(n)}
    touched: set[int] = set()
    for kept in answer.entries:
        name = kept.name.strip()
        if not name or norm(name) in players or norm(name) in NOT_NAMES:
            continue
        entry = book.find(name) or next(
            (e for a in kept.aliases if (e := book.find(a)) is not None), None
        )
        if entry is not None and entry.deleted:
            out.refused.append(f"{name}: deleted by the player")
            continue
        if entry is None and review:
            out.refused.append(f"{name}: not in the book (a review does not add)")
            continue
        new = entry is None
        if entry is None:
            entry = book.new_entry(name, turn)
            entry.card = norm(name) == norm(card_name)
        changed: list[str] = []
        for given in [name, *kept.aliases]:
            alias = given.strip()
            other = book.find(alias)
            key = norm(alias)
            if key and key not in players and key not in NOT_NAMES and other is None:
                entry.aliases.append(alias)
                changed.append("alias")
        if kept.kind in KINDS and (new or not entry.locked):
            entry.kind = kept.kind
        if kept.status in STATUSES and kept.status != entry.status:
            entry.status = kept.status
            changed.append("status")
        if not entry.locked:
            for field in ("about", "where", "lately"):
                value = getattr(kept, field).strip()
                if field == "where" and entry.kind == "place":
                    continue
                if not value or value == getattr(entry, field):
                    continue
                missing = unfound_quotes(value, source)
                if missing:
                    out.refused.append(
                        f"{entry.name}: {field} quotes what the chat does not say ({missing[0]!r})"
                    )
                    continue
                setattr(entry, field, value)
                changed.append(field)
        if any(c in ("about", "where", "lately", "alias") for c in changed):
            entry.rev += 1
            entry.written = turn
        touched.add(entry.id)
        if new and lines:
            first = first_named(entry, lines)
            if first is not None and first < entry.first_turn:
                entry.first_turn = first
        if new:
            out.added.append(entry.name + ("" if entry.about else " (stub)"))
        elif changed:
            out.changed.append(f"{entry.name} ({', '.join(dict.fromkeys(changed))})")
    if review:
        return out
    present: list[int] = []
    for name in answer.present:
        e = book.find(name)
        if e is None or e.deleted or e.id in present:
            continue
        present.append(e.id)
        if turn not in e.seen:
            e.seen.append(turn)
        if e.status != "in play" and e.id not in touched:
            e.status = "in play"
        out.present.append(e.name)
    book.present = present
    book.kept_to = turn
    return out


def join(book: Book, keep_name: str, drop_name: str) -> str:
    """Join the entry ``drop_name`` into ``keep_name``: its names become aliases, its turns join, its text fills
    what the kept one lacks, and it leaves the book. Returns what was done, or why not."""
    keep, drop = book.find(keep_name), book.find(drop_name)
    if keep is None or drop is None or keep is drop:
        return f"{keep_name} = {drop_name}: not two entries of the book"
    if keep.deleted or drop.deleted or drop.locked or drop.pinned:
        return f"{keep_name} = {drop_name}: the player's (deleted, locked or pinned)"
    for n in drop.names():
        if norm(n) not in {norm(x) for x in keep.names()}:
            keep.aliases.append(n)
    keep.seen = sorted({*keep.seen, *drop.seen})
    keep.first_turn = min(keep.first_turn, drop.first_turn)
    if not keep.locked:
        for field in ("about", "where", "lately"):
            if not getattr(keep, field).strip():
                setattr(keep, field, getattr(drop, field))
    keep.rev += 1
    book.entries.remove(drop)
    book.present = list(dict.fromkeys(keep.id if i == drop.id else i for i in book.present))
    return f"{drop.name} joined into {keep.name}"


def index_lines(book: Book) -> list[str]:
    """The book's index for the keeper: one line an entry (deleted ones left out)."""
    return [
        f"- {e.name} ({e.kind}{', ' + e.status if e.status != 'in play' else ''})"
        + (f"; also: {', '.join(e.aliases)}" if e.aliases else "")
        for e in book.entries
        if not e.deleted
    ]
