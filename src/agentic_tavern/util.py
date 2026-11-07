"""Small helpers shared by ingestion and the game loop."""

import json
import re

from pydantic import BaseModel

USER_PLACEHOLDER = "{{user}}"

# Phrases that indicate a text decides the player's action or inner state.
DECISION_VERBS = (
    r"(decides?|agrees?|chooses?|accepts?|refuses?|falls? in love|feels?|realizes?|wants?)"
)


def substitute_player[M: BaseModel](model: M, player_name: str) -> M:
    """Replace the {{user}} placeholder inside any pydantic model with the player's name."""
    escaped = json.dumps(player_name, ensure_ascii=False)[1:-1]
    raw = model.model_dump_json().replace(USER_PLACEHOLDER, escaped)
    return model.model_validate_json(raw)


def player_agency_pattern(player_name: str) -> re.Pattern:
    return re.compile(
        rf"\b({re.escape(player_name)}|the player|you)\s+{DECISION_VERBS}\b", re.IGNORECASE
    )
