"""TASK-116.1: the player's slash commands in a staged game. A line that starts with ``/`` and a known command's name
is a command, carried out by the engine as it is named, never played as a turn and never read by a model to find out
what it means; ``//`` at the start is a literal ``/`` and the line is a turn. The parsing is here, so the API, the
replay and the harness's drivers read a command the same way."""

import re
from dataclasses import dataclass

from agentic_tavern.errors import InvalidRequestError


@dataclass(frozen=True)
class CommandSpec:
    name: str
    arg: str  # what its argument is ("" for none)
    help: str


CLOSE_CHAPTER = "close-chapter"
ADD_CHARACTER = "add-character"
COMMANDS = (
    CommandSpec(
        CLOSE_CHAPTER,
        "",
        "End the chapter here: its outcome is written from the story so far, then choose the epilogue or the next "
        "chapter.",
    ),
    CommandSpec(
        ADD_CHARACTER,
        "<description>",
        "Invent a person not yet in the story (from your past, a villain not met yet, ...) with a past, motives and "
        "secrets; the director can bring them in when the story gives them a way. The description is canon.",
    ),
)
_BY_NAME = {c.name: c for c in COMMANDS}
_LINE = re.compile(r"/(?P<name>[\w-]+)(?:\s+(?P<arg>.*))?", re.DOTALL)


@dataclass(frozen=True)
class Command:
    name: str
    arg: str = ""


def is_command(text: str) -> bool:
    """The line is meant as a command: it starts with ``/`` and not with ``//``."""
    t = text.strip()
    return t.startswith("/") and not t.startswith("//")


def parse(text: str) -> Command:
    """The command ``text`` names (``InvalidRequestError`` for an unknown one, or one used wrongly)."""
    m = _LINE.fullmatch(text.strip())
    if m is None or not is_command(text):
        msg = f"not a command: {text.strip()[:80]!r}"
        raise InvalidRequestError(msg)
    name, arg = m.group("name").lower(), (m.group("arg") or "").strip()
    spec = _BY_NAME.get(name)
    if spec is None:
        known = ", ".join(f"/{c.name}" for c in COMMANDS)
        msg = f"unknown command /{name} (the commands: {known})"
        raise InvalidRequestError(msg)
    if spec.arg and not arg:
        msg = f"/{name} needs {spec.arg}"
        raise InvalidRequestError(msg)
    if not spec.arg and arg:
        msg = f"/{name} takes nothing after it"
        raise InvalidRequestError(msg)
    return Command(name, arg)


def literal(text: str) -> str:
    """A turn's text as the player meant it: a leading ``//`` is a ``/``."""
    t = text.strip()
    return t[1:] if t.startswith("//") else text
