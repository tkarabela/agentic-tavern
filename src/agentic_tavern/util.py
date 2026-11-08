"""Small helpers shared by ingestion and the game loop."""

import json
import re
from datetime import datetime

from pydantic import BaseModel

USER_PLACEHOLDER = "{{user}}"

# Phrases that indicate a text decides the player's action or inner state.
DECISION_VERBS = (
    r"(decides?|agrees?|chooses?|accepts?|refuses?|falls? in love|feels?|realizes?|wants?)"
)


def slugify(text: str, sep: str = "-") -> str:
    """``text`` as lowercase ASCII letters and digits, runs of anything else as one ``sep``; may be empty."""
    return re.sub(r"[^a-z0-9]+", sep, text.lower()).strip(sep)


def unique_id(name: str, taken: set[str], fallback: str = "char") -> str:
    """A character id for ``name`` (its ``_`` slug, or ``fallback``) not in ``taken`` and not the player's; adds it."""
    base = slugify(name, "_") or fallback
    candidate, n = base, 2
    while candidate in taken or candidate == "player":
        candidate, n = f"{base}_{n}", n + 1
    taken.add(candidate)
    return candidate


def local_time() -> str:
    """Now, in local time without an offset: ``2026-11-06T14:25:30`` (what saves record as creation time)."""
    return f"{datetime.now().astimezone():%Y-%m-%dT%H:%M:%S}"


def substitute_player[M: BaseModel](model: M, player_name: str) -> M:
    """Replace the {{user}} placeholder inside any pydantic model with the player's name."""
    escaped = json.dumps(player_name, ensure_ascii=False)[1:-1]
    raw = model.model_dump_json().replace(USER_PLACEHOLDER, escaped)
    return model.model_validate_json(raw)


def player_agency_pattern(player_name: str) -> re.Pattern:
    return re.compile(
        rf"\b({re.escape(player_name)}|the player|you)\s+{DECISION_VERBS}\b", re.IGNORECASE
    )
