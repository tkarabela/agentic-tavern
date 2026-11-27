"""A SillyTavern chat-completion preset (TASK-047.3): its prompts, their order and roles, the markers, the section formats
and the settings the request is built with, read from the preset's JSON file as SillyTavern exports it.

Only what shapes the request of a plain one-to-one chat is read; the rest of the file (group chats, impersonation,
continue, the Claude prefill, image inlining) is ignored. A preset is a third party's work: the engine carries a short
plain one of its own (``DEFAULT``), and a player names theirs in ``[chat] preset``.
"""

import hashlib
import json
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

if TYPE_CHECKING:
    from pathlib import Path

# SillyTavern's own defaults (public/scripts/openai.js, default_settings), for keys a preset file leaves out
ST_NEW_CHAT = "[Start a new Chat]"
ST_NEW_EXAMPLE_CHAT = "[Example Chat]"
ST_MAX_TOKENS = 300

# the markers: prompts whose content SillyTavern fills from the card, the persona, World Info and the chat
WORLD_BEFORE = "worldInfoBefore"
WORLD_AFTER = "worldInfoAfter"
DESCRIPTION = "charDescription"
PERSONALITY = "charPersonality"
SCENARIO = "scenario"
PERSONA = "personaDescription"
EXAMPLES = "dialogueExamples"
HISTORY = "chatHistory"
MAIN = "main"
POST_HISTORY = "jailbreak"  # SillyTavern's identifier for the post-history instructions
MARKERS = frozenset(
    {WORLD_BEFORE, WORLD_AFTER, DESCRIPTION, PERSONALITY, SCENARIO, PERSONA, EXAMPLES, HISTORY}
)

# the prompt order SillyTavern uses for every character with the global strategy (PromptManager's dummy id)
GLOBAL_ORDER_ID = 100001

ABSOLUTE = 1  # injection_position: in the chat at a depth (0: in the system part, in its order)


class PresetError(ValueError):
    """A preset file that cannot be read."""


class _Model(BaseModel):
    model_config = ConfigDict(extra="ignore")


class PresetPrompt(_Model):
    identifier: str
    name: str = ""
    role: str = "system"
    content: str = ""
    system_prompt: bool = False
    marker: bool = False
    injection_position: int = 0
    injection_depth: int = 4
    injection_order: int = 100
    injection_trigger: list[str] = []
    forbid_overrides: bool = False


class OrderEntry(_Model):
    identifier: str
    enabled: bool = True


class Preset(_Model):
    """What the request is built from. ``order``: the prompts of the system part and the markers, as the preset's
    prompt manager lists them for a character (its global order)."""

    model_config = ConfigDict(extra="ignore", populate_by_name=True)
    name: str = ""
    sha: str = ""  # the first 12 hex digits of the file's SHA-256 ('' for the built-in one)
    prompts: list[PresetPrompt] = []
    order: list[OrderEntry] = []
    new_chat_prompt: str = ST_NEW_CHAT
    new_example_chat_prompt: str = ST_NEW_EXAMPLE_CHAT
    wi_format: str = "{0}"
    scenario_format: str = "{{scenario}}"
    personality_format: str = "{{personality}}"
    squash_system_messages: bool = False
    send_if_empty: str = ""
    names_behavior: int = (
        0  # SillyTavern's character_names_behavior: -1 none, 0 default, 1 completion, 2 content
    )
    temperature: float = 1.0
    top_p: float = 1.0
    frequency_penalty: float = 0.0
    presence_penalty: float = 0.0
    max_tokens: int = Field(ST_MAX_TOKENS, alias="openai_max_tokens")

    def prompt(self, identifier: str) -> PresetPrompt | None:
        return next((p for p in self.prompts if p.identifier == identifier), None)

    def sampling(self) -> dict[str, float]:
        """The samplers SillyTavern sends to a chat-completion endpoint, as the preset sets them."""
        return {
            "top_p": self.top_p,
            "frequency_penalty": self.frequency_penalty,
            "presence_penalty": self.presence_penalty,
        }


def _order(data: dict[str, Any]) -> list[dict]:
    """The preset's prompt order for the global strategy (the first one listed if it names no global one)."""
    orders = data.get("prompt_order") or []
    if not isinstance(orders, list) or not orders:
        return []
    chosen = next(
        (o for o in orders if isinstance(o, dict) and o.get("character_id") == GLOBAL_ORDER_ID),
        orders[0],
    )
    return chosen.get("order") or [] if isinstance(chosen, dict) else []


def parse_preset(data: object, name: str = "", sha: str = "") -> Preset:
    """A preset from its exported JSON (PresetError if it is not one)."""
    if not isinstance(data, dict) or not isinstance(data.get("prompts"), list):
        msg = f"{name or 'the preset'}: not a SillyTavern chat-completion preset (no prompts)"
        raise PresetError(msg)
    try:
        return Preset.model_validate({**data, "name": name, "sha": sha, "order": _order(data)})
    except ValidationError as exc:
        msg = f"{name or 'the preset'}: {exc}"
        raise PresetError(msg) from exc


def load_preset(path: Path) -> Preset:
    """The preset in ``path`` (PresetError if it cannot be read)."""
    try:
        raw = path.read_bytes()
        data = json.loads(raw.decode("utf-8-sig"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        msg = f"{path}: {exc}"
        raise PresetError(msg) from exc
    return parse_preset(data, path.stem, hashlib.sha256(raw).hexdigest()[:12])


def _p(identifier: str, content: str = "", *, marker: bool = False, system: bool = True) -> dict:
    return {
        "identifier": identifier,
        "name": identifier,
        "role": "system",
        "content": content,
        "marker": marker,
        "system_prompt": system,
    }


# The engine's own preset: a plain one, in the shape SillyTavern's default has (main prompt, the card, the persona,
# the examples, the chat, the post-history slot), worded here.
DEFAULT_DATA: dict[str, Any] = {
    "prompts": [
        _p(
            MAIN,
            "You are the narrator of an interactive story. A human plays {{user}}; you write the world and every "
            "other character in it, {{char}} among them. Never write {{user}}'s words, actions or thoughts. Go on "
            "from the last message, keep to what the story has established, and end your reply where {{user}} would "
            "want to answer.",
        ),
        _p(WORLD_BEFORE, marker=True),
        _p(DESCRIPTION, marker=True),
        _p(PERSONALITY, marker=True),
        _p(SCENARIO, marker=True),
        _p(WORLD_AFTER, marker=True),
        _p(PERSONA, marker=True),
        _p(EXAMPLES, marker=True),
        _p(HISTORY, marker=True),
        _p(POST_HISTORY, ""),
    ],
    "prompt_order": [
        {
            "character_id": GLOBAL_ORDER_ID,
            "order": [
                {"identifier": i, "enabled": True}
                for i in (
                    MAIN,
                    WORLD_BEFORE,
                    DESCRIPTION,
                    PERSONALITY,
                    SCENARIO,
                    WORLD_AFTER,
                    PERSONA,
                    EXAMPLES,
                    HISTORY,
                    POST_HISTORY,
                )
            ],
        }
    ],
    "new_chat_prompt": "[The story begins]",
    "new_example_chat_prompt": "[An example of the writing]",
    "personality_format": "{{char}}'s personality: {{personality}}",
    "scenario_format": "Scenario: {{scenario}}",
    "squash_system_messages": True,
    "temperature": 1.0,
    "top_p": 1.0,
    "openai_max_tokens": 1024,
}
DEFAULT = parse_preset(DEFAULT_DATA, "built-in")
