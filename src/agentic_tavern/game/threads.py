"""TASK-065.4: the open threads a long game piles up.

An answer moves a thread when the adjudicator's ``thread_updates`` name it (whatever the status) or the director's
chosen beat acts on it; the turn is kept in ``GameState.thread_moved`` (a thread's first entry is the turn it was
added). The director is shown in full the open threads moved lately and in any case the ``FULL_THREADS`` most
recently moved, the others by one line (``prompts.director_threads``).

Beyond ``OPEN_CAP`` open threads, the stalest of those untouched for ``SHELVE_AFTER`` turns or more are shelved: kept
with their status and listed in no prompt. A shelved thread is open again when the turn names it (the player's input
or the previous turn's events, by a distinctive word of its title: ``named``) or an answer moves it.
"""

import re
from collections import Counter
from typing import TYPE_CHECKING

from .enums import ThreadStatus

if TYPE_CHECKING:
    from collections.abc import Iterable

    from .state import GameState

RECENT_TURNS = 20  # the director sees in full the open threads moved in this many turns
FULL_THREADS = 8  # and in any case this many, the most recently moved
OPEN_CAP = 12  # beyond this many open threads the stale ones are shelved
SHELVE_AFTER = 30  # a thread untouched this many turns may be shelved

CLOSED = (ThreadStatus.RESOLVED, ThreadStatus.DROPPED)
_WORD = re.compile(r"[A-Za-z][A-Za-z'-]+")
MIN_WORD = 4  # shorter title words never name a thread
STEM = 5  # words compare by their first letters ('smuggler', 'smugglers')
COMMON = 2  # a title word shared with this many other titles names none of them
_STOP = frozenset(
    {
        "about",
        "after",
        "again",
        "against",
        "before",
        "being",
        "between",
        "their",
        "there",
        "these",
        "those",
        "under",
        "where",
        "which",
        "while",
        "with",
        "within",
        "without",
        "from",
        "into",
        "over",
        "that",
        "this",
        "what",
        "whether",
        "will",
        "would",
        "should",
        "could",
    }
)


def status(game: GameState, tid: str) -> ThreadStatus:
    return game.thread_status.get(tid, ThreadStatus.OPEN)


def last_moved(game: GameState, tid: str) -> int:
    """The turn an answer last moved the thread, or it was added. A save from before TASK-065 has no record: its
    threads count as moved on the turn it is read on (``note_unknown``), so nothing is shelved early."""
    return game.thread_moved.get(tid, game.turn)


def note_unknown(game: GameState) -> None:
    for t in game.threads:
        game.thread_moved.setdefault(t.id, game.turn)


def moved(game: GameState, ids: Iterable[str]) -> list[str]:
    """Record that answers moved these threads this turn; a shelved one is open again. Returns the ids reopened."""
    back = []
    for tid in ids:
        if tid in game.thread_status:
            game.thread_moved[tid] = game.turn
            if tid in game.shelved_threads:
                game.shelved_threads.remove(tid)
                back.append(tid)
    return back


def open_ids(game: GameState) -> list[str]:
    """The open threads in the list (not closed, not shelved), in the list's order."""
    shelved = set(game.shelved_threads)
    return [t.id for t in game.threads if status(game, t.id) not in CLOSED and t.id not in shelved]


def shelve(game: GameState) -> list[str]:
    """Beyond ``OPEN_CAP`` open threads, shelve the stalest untouched for ``SHELVE_AFTER`` turns or more (the
    earliest added first among equals). Returns the ids shelved."""
    ids = open_ids(game)
    over = len(ids) - OPEN_CAP
    if over <= 0:
        return []
    order = {tid: i for i, tid in enumerate(ids)}
    stale = sorted(
        (tid for tid in ids if game.turn - last_moved(game, tid) >= SHELVE_AFTER),
        key=lambda tid: (last_moved(game, tid), order[tid]),
    )[:over]
    game.shelved_threads += stale
    return stale


def _stems(text: str) -> set[str]:
    return {
        w.lower().removesuffix("'s")[:STEM]
        for w in _WORD.findall(text)
        if len(w) >= MIN_WORD and w.lower() not in _STOP
    }


def distinctive(game: GameState, tid: str) -> set[str]:
    """A title's distinctive words, as stems: none shared with ``COMMON`` or more of the other titles."""
    titles = {t.id: t.title for t in game.threads}
    common = Counter(s for other, title in titles.items() if other != tid for s in _stems(title))
    return {s for s in _stems(titles.get(tid, "")) if common[s] < COMMON}


def named(game: GameState, text: str, words: int = 1) -> list[str]:
    """The shelved threads ``text`` names: ``words`` or more distinctive words of the title in it."""
    found = _stems(text)
    return [tid for tid in game.shelved_threads if len(distinctive(game, tid) & found) >= words]


def reopen_named(game: GameState, text: str) -> list[str]:
    """At a turn's start: the shelved threads the player's input or the previous turn's events name are open
    again. Returns their ids."""
    note_unknown(game)
    events = " ".join(e.description for e in game.ledger if e.turn == game.turn - 1)
    back = named(game, f"{text} {events}")
    for tid in back:  # counted as moved, so the end of this turn does not shelve it again
        game.shelved_threads.remove(tid)
        game.thread_moved[tid] = game.turn
    return back
