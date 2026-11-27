"""SillyTavern's macros, the ones a preset and a card use in a plain one-to-one chat (TASK-047.3).

``{{user}}``, ``{{char}}`` (and the V1 cards' ``<USER>`` and ``<BOT>``), the card's fields (``{{description}}``,
``{{personality}}``, ``{{scenario}}``, ``{{persona}}``, ``{{mesExamples}}``), ``{{original}}`` in a card's override of
a preset prompt, ``{{random:…}}`` and ``{{pick:…}}``, ``{{newline}}``, ``{{trim}}``, ``{{noop}}`` and the
``{{// comments}}``. A macro it does not know is left as written, as SillyTavern leaves one.

``{{random}}`` draws from the ``rng`` it is given, so a game seeds it and a replay draws the same. SillyTavern draws
from ``Math.random`` on every request, so a request with one may differ from a recorded one there; ``{{pick}}`` is
stable for the chat in both, though not the same choice as SillyTavern's (its seed is the chat's id).
"""

import hashlib
import random
import re
from dataclasses import dataclass, field

_MACRO = re.compile(r"\{\{([^{}]*)\}\}")
_TRIM = re.compile(r"(?:\r?\n)*\{\{trim\}\}(?:\r?\n)*", re.IGNORECASE)
_V1 = re.compile(r"<USER>|<BOT>", re.IGNORECASE)


@dataclass
class Macros:
    """The values the macros stand for. ``fields``: the card's and the persona's text by macro name (lower case),
    each already substituted (SillyTavern's ``baseChatReplace``)."""

    user: str
    char: str
    fields: dict[str, str] = field(default_factory=dict)
    rng: random.Random = field(default_factory=random.Random)
    seed: str = ""  # what {{pick}} is stable for (the game's id)

    def _choices(self, body: str) -> list[str]:
        """The options of ``random:a,b`` or ``random::a::b`` (``body`` is what follows the colon)."""
        if body.startswith(":"):
            return body[1:].split("::")
        return [c.replace("##COMMA##", ",") for c in body.replace("\\,", "##COMMA##").split(",")]

    def _one(self, name: str, original: str | None) -> str | None:
        key = name.strip()
        low = key.lower()
        if low == "user":
            return self.user
        if low in ("char", "charifnotgroup"):
            return self.char
        if key.startswith("//") or low == "noop":
            return ""
        if low == "newline":
            return "\n"
        if low == "original":
            return original if original is not None else None
        if low in self.fields:
            return self.fields[low]
        for kind in ("random", "pick"):
            if low.startswith(kind + ":"):  # also "random::a::b"
                options = self._choices(key[len(kind) + 1 :])
                if kind == "random":
                    return self.rng.choice(options) if options else ""
                digest = hashlib.sha256(f"{self.seed}:{key}".encode()).digest()
                return options[int.from_bytes(digest[:4], "big") % len(options)] if options else ""
        return None

    def sub(self, text: str, original: str | None = None) -> str:
        """``text`` with its macros substituted (one pass, as values are already substituted)."""
        if not text:
            return text
        text = _TRIM.sub("", text)
        text = _V1.sub(lambda m: self.user if m[0].upper() == "<USER>" else self.char, text)

        def repl(m: re.Match[str]) -> str:
            value = self._one(m[1], original)
            return m[0] if value is None else value

        return _MACRO.sub(repl, text)

    def base(self, text: str) -> str:
        """A card field or the persona as SillyTavern prepares it (``baseChatReplace``): trimmed, macros substituted,
        carriage returns removed."""
        return self.sub(text.strip()).replace("\r", "")
