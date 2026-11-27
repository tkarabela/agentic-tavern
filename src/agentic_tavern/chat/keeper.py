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
things and groups in it, which the storyteller will be shown later so that what was established stays true after it \
has scrolled out of view. A wrong entry is worse than a missing one: the storyteller will believe it.

You are given the book's index, the entries the new passage touches, who was in the scene before it, the exchange \
before it (already kept, for context only) and the new passage. Answer with:

- "present": everyone and everything that is in the scene at the end of the passage, by the name in the book (or \
the new name). Not {user}: {user} is the player and gets no entry.
- "entries": only the entries to add or change.

Which entries:
- Add an entry for every person, place, thing or group the passage names or keeps referring to, even one that is \
only spoken of: someone who is talked about, a place someone plans to go, a contract, a key or a letter handed \
over. Something that matters to the story gets its own entry even if another entry mentions it. Leave out only \
passing scenery.
- One entry is one person, place, thing or group. A group is not its building or its leader, a person is not their \
house, and two things of the same sort (two candles, two letters) are two entries.
- Aliases are only other names the story has used for that very same one ("the tall man" once the story shows he is \
Hallow). Never an alias for something that is only connected to it. When you are not sure two are the same, make \
two entries.
- Before adding a person, check the index and the touched entries: someone described before ("the man in muddy \
boots") and named or seen again now is the existing entry, with the new name as an alias.

What to write:
- "about": 60 to 120 words, plain prose, no lists, written once there is something to say: who or what it is, looks \
and manner in a phrase, ties to {user} and to others. Lasting facts only: names, ages, roles, numbers, promises, \
what was agreed. Not where it is now, and not what is about to happen.
- "where" (people and things only, not places): where it was left, or who has it, in one line, as of the end of the \
passage.
- "lately": what changed most recently, in one line, as of the end of the passage.
- "where" and "lately" replace the old lines, so write them whole. Everyone in the scene who moved, and everyone \
who was in the scene before and is not at the end, gets a new "where".
- Who did what: read who asked, who offered, who refused and who agreed, and write it that way round. Numbers, \
prices and counts exactly as the story gives them.
- What the narration shows is fact. What a character only says (about the past, about others, about what they are \
owed, about their own powers or rank) is their claim, and is written as one: "Thistle says she is owed...".
- Change an entry only when the passage establishes something new or contradicts the entry's lines. Do not rewrite \
an entry in other words.
- Never invent: write only what the passage, the exchange before it, the card or the entry already says.

The story is played from this card ({char}):

{card}"""


REVIEW = """You check the lorebook of a roleplay story while it is played: short entries about the people, places, \
things and groups in it, which the storyteller will be shown later. A wrong or out-of-date line is worse than a \
missing one: the storyteller will believe it. Another keeper adds and changes entries after each reply, but only \
those the newest reply touches; your job is everything it missed.

You are given the whole book and the last stretch of the story. Read every entry against the story as it stands at \
the end of the passage, and answer with:

- "entries": only existing entries (by their name in the book) that need a correction, with only the corrected \
fields. Correct:
  - "where" (people and things, not places) and "lately" that the passage has left behind: someone who has moved or \
left, a thing now with someone else, a scene that is over. "where" is where it is now, or where it was last left; \
"lately" is the latest change to it.
  - "about" that holds a plan which has since happened, failed or been dropped, or a passing state: rewrite it with \
the lasting facts only.
  - a line that is wrong: who did what the wrong way round, a number not as the story gives it, a detail nobody \
said, or a character's word written as fact (write it as their claim: "she says...").
- "same": pairs of entries the story has shown to be one person, place, thing or group (a description that turned \
out to be a named person; one place under two names). Not things that are only connected: a group and its \
building, a person and their house, two things of the same sort.

Leave right entries alone, and do not rewrite in other words. Write only what the story, the card or the entry \
already says. {user} is the player and has no entry.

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


def user_message(
    book: Book,
    passage: Sequence[ChatLine],
    user: str,
    char: str,
    *,
    before: Sequence[ChatLine] = (),
) -> str:
    """The keeper's user message: the index, the entries the passage touches (those named in it and those last
    present), who was in the scene before it, the exchange before it (``before``, already kept) and the passage."""
    texts = [x.text for x in passage]
    touched = {e.id: e for e in named_in(book, texts)}
    for i in book.present:
        e = book.get(i)
        if e is not None and not e.deleted:
            touched.setdefault(e.id, e)
    index = "\n".join(index_lines(book)) or "(empty)"
    entries = block(e for e in touched.values() if e.about.strip()) or "(none yet)"
    scene = [e.name for i in book.present if (e := book.get(i)) is not None and not e.deleted]

    def said(lines: Sequence[ChatLine]) -> str:
        return "\n\n".join(f"{user if x.role == 'user' else char}: {x.text}" for x in lines)

    parts = [
        f"The book's index:\n{index}",
        f"The entries this passage touches:\n{entries}",
        f"In the scene before the passage: {', '.join(scene) or '(not known)'}",
    ]
    if before:
        parts.append(
            f"The exchange before the passage (already kept, for context only):\n{said(before)}"
        )
    parts.append(f"The new passage:\n{said(passage)}")
    return "\n\n".join(parts)


def review_system(card: NormalizedCard, user: str, char: str) -> str:
    """The review's system part, the same on every review of a game."""
    return (
        REVIEW.replace("{user}", user)
        .replace("{char}", char)
        .replace("{card}", card_text(card).replace("{{user}}", user).replace("{{char}}", char))
    )


def review_message(book: Book, passage: Sequence[ChatLine], user: str, char: str) -> str:
    """The review's user message: every written entry (with the turn it was last written) and the passage."""
    entries = (
        "\n\n".join(f"[last written at turn {e.written}] {e.text()}" for e in book.live())
        or "(none yet)"
    )
    first, last = passage[0].turn, passage[-1].turn
    lines = "\n\n".join(f"{user if x.role == 'user' else char}: {x.text}" for x in passage)
    return (
        f"The book:\n{entries}\n\nThe last stretch of the story (turns {first} to {last}):\n{lines}"
    )
