"""TASK-104.4: a game downloaded as a file: the story as Markdown, or as a SillyTavern chat (``.jsonl``).

Both hold the story as the player read it: the opening, the player's turns, the prose and the chapter marks, in order.
The pipeline's steps and the system lines stay out.
"""

import json
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from .enums import STORY_KINDS, EntryKind
from .prompts import name_of

if TYPE_CHECKING:
    from .state import Entry, GameState


def _story(game: GameState) -> list[Entry]:
    return [
        e
        for e in game.transcript
        if (e.kind in STORY_KINDS or e.kind == EntryKind.CHAPTER) and e.text.strip()
    ]


def _speaker(game: GameState, e: Entry) -> str:
    """Who an entry is from: the player, an NPC's line (0.1.0 saves), or the story (the card's name)."""
    if e.kind == EntryKind.PLAYER:
        return game.player.name
    if e.kind == EntryKind.DIALOGUE and e.speaker_id:
        return name_of(game, e.speaker_id)
    return game.base.card_name


def markdown(game: GameState) -> str:
    """The story as a Markdown document."""
    title = game.title or game.base.card_name
    lines = [
        f"# {title}",
        "",
        f"*{game.base.card_name}, played by {game.player.name}"
        + (f", started {game.created_at.replace('T', ' ')}" if game.created_at else "")
        + "*",
    ]
    for e in _story(game):
        text = e.text.strip()
        lines.append("")
        if e.kind == EntryKind.CHAPTER:
            lines.append(f"## {text}")
        elif e.kind == EntryKind.PLAYER:
            lines.append(f"**{game.player.name}:** {text}")
        elif e.kind == EntryKind.DIALOGUE:
            lines.append(f"**{_speaker(game, e)}:** {text}")
        else:
            lines.append(text)
    return "\n".join(lines) + "\n"


def _when(game: GameState) -> datetime:
    try:
        return datetime.fromisoformat(game.created_at)
    except ValueError:
        return datetime.now(UTC)


def sillytavern(game: GameState) -> str:
    """The story as a SillyTavern chat file: a header line, then one message per line. A chapter mark is a system
    message (SillyTavern shows it and leaves it out of its prompts)."""
    when = _when(game)
    header = {
        "user_name": game.player.name,
        "character_name": game.base.card_name,
        "create_date": f"{when:%Y-%m-%d@%Hh%Mm%Ss}",
        "chat_metadata": {},
    }
    lines = [json.dumps(header, ensure_ascii=False)]
    for e in _story(game):
        message = {
            "name": _speaker(game, e),
            "is_user": e.kind == EntryKind.PLAYER,
            "is_system": e.kind == EntryKind.CHAPTER,
            "send_date": when.isoformat(),
            "mes": e.text.strip(),
            "extra": {"agentic_tavern": {"turn": e.turn, "kind": str(e.kind)}},
        }
        lines.append(json.dumps(message, ensure_ascii=False))
    return "\n".join(lines) + "\n"
