"""The keeper's request (TASK-048.2): after a reply, one structured call reads the exchanges not yet kept, the book's
index and the entries those exchanges touch, and answers who and what is in the scene and what to add or change.

The system part is the same for the whole game (the rules, the card's own text), so a provider's prefix cache holds
it; what changes is in the user message. The keeper is the low-tier role (RES-014.F5): the rules are short and
concrete, and the answer is a small JSON object.
"""

from typing import TYPE_CHECKING

from .book import block, index_lines, named_in

if TYPE_CHECKING:
    from collections.abc import Sequence

    from agentic_tavern.cards import NormalizedCard

    from .book import Book
    from .prompt import ChatLine

CARD_CHARS = 4000  # the card's text shown to the keeper, at most

SYSTEM = """You keep the lorebook of a roleplay story while it is played: short entries about the people, places, \
things and groups in it, which the storyteller will be shown later so that what was established stays true after \
it has scrolled out of view.

You are given the book's index, the entries the new passage touches, and the new passage. Answer with:

- "present": everyone and everything that is in the scene at the end of the passage, by the name in the book (or \
the new name). Not {user}: {user} is the player and gets no entry.
- "entries": only the entries to add or change.
  - Add an entry for every person, place, thing or group the passage names or keeps referring to, even one that is \
only spoken of: someone who is talked about, a place someone plans to go, a contract, a key or a letter handed over. \
Leave out only passing scenery. Give its kind and the other names the story has used for it.
  - Write "about" (60 to 120 words, plain prose, no lists) once there is something to say: who or what it is, looks \
and manner in a phrase, ties to {user} and to others. Keep what the story established: names, ages, roles, numbers, \
promises. What a character only said or claimed is written as their claim ("she says she is the duke's niece").
  - "where": where it was left, or who has it, in one line. "lately": what changed lately, in one line. These two \
replace the old lines, so write them whole.
  - Change an entry only when the passage establishes something new or contradicts the entry's current lines. Do \
not rewrite an entry in other words.
  - The same person or thing under a new name is the existing entry: add the new name to its aliases.
  - Never invent: write only what the passage or the entry already says.

The story is played from this card ({char}):

{card}"""


def card_text(card: NormalizedCard) -> str:
    """The card's own text as the keeper reads it: description, personality, scenario (cut to ``CARD_CHARS``)."""
    parts = [card.description.strip(), card.personality.strip(), card.scenario.strip()]
    text = "\n\n".join(p for p in parts if p)
    return text[:CARD_CHARS]


def system(card: NormalizedCard, user: str, char: str) -> str:
    """The keeper's system part, the same on every turn of a game."""
    return (
        SYSTEM.replace("{user}", user)
        .replace("{char}", char)
        .replace("{card}", card_text(card).replace("{{user}}", user).replace("{{char}}", char))
    )


def user_message(book: Book, passage: Sequence[ChatLine], user: str, char: str) -> str:
    """The keeper's user message: the index, the entries the passage touches (those named in it and those last
    present), and the passage."""
    texts = [x.text for x in passage]
    touched = {e.id: e for e in named_in(book, texts)}
    for i in book.present:
        e = book.get(i)
        if e is not None and not e.deleted:
            touched.setdefault(e.id, e)
    index = "\n".join(index_lines(book)) or "(empty)"
    entries = block(e for e in touched.values() if e.about.strip()) or "(none yet)"
    lines = "\n\n".join(f"{user if x.role == 'user' else char}: {x.text}" for x in passage)
    return (
        f"The book's index:\n{index}\n\n"
        f"The entries this passage touches:\n{entries}\n\n"
        f"The new passage:\n{lines}"
    )
