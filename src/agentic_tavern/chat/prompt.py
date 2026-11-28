"""The chat mode's request, built as SillyTavern 1.19 builds a chat-completion request (TASK-047.4 to .6).

``build`` follows ``public/scripts/openai.js`` (``preparePromptsForChatCompletion``, ``populateChatCompletion``,
``populationInjectionPrompts``, ``populateChatHistory``, ``populateDialogueExamples``, ``squashSystemMessages``) for a
one-to-one chat on an OpenAI-compatible endpoint: the preset's prompts in their order, the card's fields at its
markers, the card's own main prompt and post-history line in place of the preset's, the examples, "{History start}"
and the chat, the in-chat injections at their depths, and consecutive system messages squashed when the preset says so.
SillyTavern sends no prefill to such an endpoint, so none is built.

World Info: a card's lorebook is not scanned. The World Info (before) marker carries the chat mode's own book
(``world_before``: TASK-048.4's core block), formatted by the preset's ``wi_format`` as ``formatWorldInfo`` formats
it; the book's newcomers are an in-chat injection at depth 3 (TASK-048.5).

What SillyTavern does that is not here: group
chats, continue and impersonate, tool calls, images, and its token budget, which fits the history newest first. In
its place ``fit`` caps the prompt and drops the oldest exchanges in blocks (TASK-047.6), so the request's history
begins at the same message from one cut to the next and a provider's prefix cache keeps matching.
"""

import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from .macros import Macros
from .preset import (
    ABSOLUTE,
    DESCRIPTION,
    EXAMPLES,
    HISTORY,
    MAIN,
    PERSONA,
    PERSONALITY,
    POST_HISTORY,
    SCENARIO,
    WORLD_AFTER,
    WORLD_BEFORE,
)

if TYPE_CHECKING:
    import random
    from collections.abc import Callable, Sequence

    from agentic_tavern.cards import NormalizedCard

    from .preset import Preset

ROLES = ("system", "user", "assistant")
EXTENSION_ORDER = (
    100  # the order group SillyTavern's extension prompts (the card's depth prompt) belong to
)
NAMES_CONTENT = 2  # names_behavior: every chat message starts with its speaker's name
# the messages ``squashSystemMessages`` never merges (by SillyTavern's identifiers)
NEW_CHAT, NEW_EXAMPLE = "newMainChat", "newChat"
_UNSQUASHED = frozenset({NEW_CHAT, NEW_EXAMPLE, "groupNudge"})
# the prompts ``populateChatCompletion`` adds to the system part; any other is added only if it is the preset's own
# (``system_prompt`` false)
_ADDED = frozenset(
    {
        WORLD_BEFORE,
        MAIN,
        WORLD_AFTER,
        DESCRIPTION,
        PERSONALITY,
        SCENARIO,
        PERSONA,
        "nsfw",
        POST_HISTORY,
    }
)
_ADDED_LAST = "enhanceDefinitions"

# the estimate of a prompt's size that the cap is held to: characters per token, and a message's overhead. On
# EXP-066's 1,600 recorded DeepSeek requests (devel TASK-047) it came out 6 to 30 % above the billed prompt
CHARS_PER_TOKEN = 3.6
TOKENS_PER_MESSAGE = 4


@dataclass
class ChatLine:
    """One message of the chat: ``user`` (the player's) or ``assistant`` (the writer's, the greeting first)."""

    role: str
    text: str
    turn: int = 0  # the turn it was written in (not sent; the book's core is chosen by it)


@dataclass
class Injection:
    """Text put into the chat at ``depth`` messages from its end (0: after the last), as SillyTavern's in-chat
    extension prompts are (TASK-047.5): the card's depth prompt now, the book's entries later."""

    content: str
    depth: int
    role: str = "system"
    source: str = ""  # what put it there, for the step's record


@dataclass
class _Msg:
    role: str
    content: str
    ident: str = ""
    name: str = ""

    def out(self) -> dict[str, str]:
        return {
            "role": self.role,
            "content": self.content,
            **({"name": self.name} if self.name else {}),
        }


@dataclass
class Built:
    """A request: its messages, and what was left out of the chat to fit the cap."""

    messages: list[dict[str, str]]
    cut: int = 0  # the chat's oldest messages left out
    tokens: int = 0  # the estimate the cap was held to
    injections: list[str] = field(
        default_factory=list
    )  # where each injection went, as readable lines


def estimate(messages: Sequence[dict[str, str]]) -> int:
    """A prompt's size in tokens as the cap counts it (on the large side; see ``CHARS_PER_TOKEN``)."""
    chars = sum(len(m.get("content", "")) + len(m.get("name", "")) for m in messages)
    return int(chars / CHARS_PER_TOKEN) + TOKENS_PER_MESSAGE * len(messages)


def macros_for(
    card: NormalizedCard, persona: str, user: str, rng: random.Random | None = None, seed: str = ""
) -> Macros:
    """The macros of a chat with ``card`` and the persona ``persona`` of the player ``user``."""
    m = Macros(user=user, char=card.name, seed=seed)
    if rng is not None:
        m.rng = rng
    m.fields = {
        "description": m.base(card.description),
        "personality": m.base(card.personality),
        "scenario": m.base(card.scenario),
        "persona": m.base(persona),
        "mesexamples": m.base(card.mes_example),
        "mesexamplesraw": card.mes_example.strip(),
        "charprompt": m.base(card.system_prompt),
        "charinstruction": m.base(card.post_history_instructions),
        "chardepthprompt": m.base(card.depth_prompt),
    }
    return m


def example_blocks(examples: str, user: str, char: str) -> list[list[_Msg]]:
    """The card's example dialogue, block by block (``parseMesExamples``, then ``parseExampleIntoIndividual``): in a
    block, a line that starts with a speaker's name starts that speaker's message, and the name is taken off it."""
    if not examples or examples == "<START>":
        return []
    if not examples.startswith("<START>"):
        examples = "<START>\n" + examples.strip()
    blocks: list[list[_Msg]] = []
    for part in _START.split(examples)[1:]:
        # the block's heading line is not in it, as SillyTavern skips it
        lines = f"{part.strip()}\n".split("\n")
        out: list[_Msg] = []
        current: list[str] = []
        speaker = ""
        for line in lines:
            who = (
                "user"
                if line.startswith(f"{user}:")
                else "char"
                if line.startswith(f"{char}:")
                else ""
            )
            if who and speaker and who != speaker:
                out.append(_example(speaker, current, user, char))
                current = []
            speaker = who or speaker
            current.append(line)
        if speaker:
            out.append(_example(speaker, current, user, char))
        blocks.append(out)
    return blocks


_START = re.compile(r"<START>", re.IGNORECASE)


def _example(speaker: str, lines: list[str], user: str, char: str) -> _Msg:
    name, label = (user, "example_user") if speaker == "user" else (char, "example_assistant")
    return _Msg("system", "\n".join(lines).replace(f"{name}:", "", 1).strip(), label, label)


def _inject(
    history: list[_Msg],
    preset_prompts: list[tuple[str, str, int, int]],
    extensions: list[Injection],
) -> list[str]:
    """Put the in-chat prompts into ``history`` (oldest first) at their depths, as ``populationInjectionPrompts``:
    at each depth, by order group (high first), one message per role (system, user, assistant) joining that role's
    prompts. ``preset_prompts``: (content, role, depth, order) of the preset's in-chat prompts. Returns where each
    went."""
    depths = [d for _, _, d, _ in preset_prompts] + [x.depth for x in extensions]
    if not depths:
        return []
    placed: list[str] = []
    rev = list(reversed(history))
    inserted = 0
    for depth in range(max(depths) + 1):
        here = [p for p in preset_prompts if p[2] == depth and p[0]]
        orders = sorted({EXTENSION_ORDER, *(p[3] for p in here)}, reverse=True)
        found: list[_Msg] = []
        for order in orders:
            for role in ROLES:
                own = "\n".join(c for c, r, _, o in here if r == role and o == order)
                ext = ""
                if order == EXTENSION_ORDER:
                    ext = "\n".join(
                        x.content.strip() for x in extensions if x.depth == depth and x.role == role
                    )
                joint = "\n".join(s.strip() for s in (own, ext) if s)
                if joint:
                    found.append(_Msg(role, joint, f"injection@{depth}"))
        if found:
            at = depth + inserted
            rev[at:at] = found
            inserted += len(found)
            sources = [x.source or "injection" for x in extensions if x.depth == depth]
            sources += ["preset prompt" for p in here]
            placed.append(
                f"depth {depth}: {', '.join(sources)} ({', '.join(m.role for m in found)})"
            )
    history[:] = list(reversed(rev))
    return placed


def _squash(messages: list[_Msg]) -> list[_Msg]:
    """``squashSystemMessages``: empty system messages dropped, consecutive unnamed system messages joined."""
    out: list[_Msg] = []
    for m in messages:
        if m.role == "system" and not m.content:
            continue
        mergeable = m.role == "system" and not m.name and m.ident not in _UNSQUASHED
        last = out[-1] if out else None
        if (
            mergeable
            and last
            and last.role == "system"
            and not last.name
            and last.ident not in _UNSQUASHED
        ):
            last.content += "\n" + m.content
        else:
            out.append(_Msg(m.role, m.content, m.ident, m.name))
    return out


def build(
    preset: Preset,
    card: NormalizedCard,
    persona: str,
    user: str,
    chat: Sequence[ChatLine],
    *,
    cut: int = 0,
    injections: Sequence[Injection] = (),
    rng: random.Random | None = None,
    seed: str = "",
    world_before: str = "",
) -> Built:
    """The request for the next reply to ``chat``, leaving out its ``cut`` oldest messages; ``world_before``: the
    text of the World Info (before) marker, unformatted."""
    m = macros_for(card, persona, user, rng, seed)
    f = m.fields
    system_parts: dict[int, list[_Msg]] = {}
    in_chat: list[tuple[str, str, int, int]] = []
    examples_at = history_at = -1
    index = 0
    for entry in preset.order:
        p = preset.prompt(entry.identifier)
        if p is None:
            continue
        triggered = not p.injection_trigger or "normal" in [t.lower() for t in p.injection_trigger]
        on = entry.enabled and triggered
        if not on and p.identifier != MAIN:
            continue
        here, index = index, index + 1
        if p.identifier == EXAMPLES:
            examples_at = here
            continue
        if p.identifier == HISTORY:
            history_at = here
            continue
        content = _content(p.identifier, p.content if on else "", p.forbid_overrides, preset, m, f)
        if p.identifier == WORLD_BEFORE and on:
            content = format_world_info(world_before, preset)
        if p.injection_position == ABSOLUTE:
            in_chat.append((content, p.role or "system", p.injection_depth, p.injection_order))
            continue
        if p.identifier in _ADDED or not p.system_prompt or p.identifier == _ADDED_LAST:
            system_parts[here] = [_Msg(p.role or "system", content, p.identifier)]

    examples: list[_Msg] = []
    for block in example_blocks(f["mesexamples"], user, card.name):
        examples.append(_Msg("system", m.sub(preset.new_example_chat_prompt), NEW_EXAMPLE))
        examples.extend(block)

    # an empty message is not sent (``ChatCompletion.insert`` skips it)
    lines = [x for x in list(chat)[cut:] if x.text]
    history = [
        _Msg(x.role, _named(x, preset, user, card.name).replace("\r", ""), "chatHistory")
        for x in lines
    ]
    extensions = list(injections)
    if card.depth_prompt:
        extensions.insert(
            0,
            Injection(
                m.sub(f["chardepthprompt"]),
                card.depth_prompt_depth,
                card.depth_prompt_role,
                "card's depth prompt",
            ),
        )
    placed = _inject(history, in_chat, [x for x in extensions if x.content.strip()])
    if history and history[-1].role == "assistant" and preset.send_if_empty:
        history.append(_Msg("user", preset.send_if_empty, "emptyUserMessageReplacement"))
    history.insert(0, _Msg("system", m.sub(preset.new_chat_prompt), NEW_CHAT))

    flat: list[_Msg] = []
    for i in range(index):
        if i == examples_at:
            flat.extend(examples)
        elif i == history_at:
            flat.extend(history)
        else:
            flat.extend(system_parts.get(i, []))
    flat = _squash(flat) if preset.squash_system_messages else [x for x in flat if x.content]
    messages = [x.out() for x in flat]
    return Built(messages, cut, estimate(messages), placed)


def format_world_info(text: str, preset: Preset) -> str:
    """``formatWorldInfo``: nothing for nothing; the text in the preset's ``wi_format`` (``{0}``), or as it is."""
    if not text:
        return ""
    if not preset.wi_format.strip():
        return text
    return preset.wi_format.replace("{0}", text)


def _named(line: ChatLine, preset: Preset, user: str, char: str) -> str:
    if preset.names_behavior == NAMES_CONTENT:
        return f"{user if line.role == 'user' else char}: {line.text}"
    return line.text


def _content(
    identifier: str,
    content: str,
    forbid_overrides: bool,  # noqa: FBT001 - the prompt's own flag
    preset: Preset,
    m: Macros,
    f: dict[str, str],
) -> str:
    """A prompt's text: a marker's from the card or the persona, the card's own main prompt or post-history line
    in place of the preset's (``{{original}}`` is the preset's), any other the preset's, with its macros."""
    if identifier in (WORLD_BEFORE, WORLD_AFTER):
        return ""  # filled by ``build`` (World Info before: the book's core) or empty
    if identifier == DESCRIPTION:
        return m.sub(f["description"])
    if identifier == PERSONALITY:
        return (
            m.sub(preset.personality_format)
            if f["personality"] and preset.personality_format
            else f["personality"]
        )
    if identifier == SCENARIO:
        return (
            m.sub(preset.scenario_format)
            if f["scenario"] and preset.scenario_format
            else f["scenario"]
        )
    if identifier == PERSONA:
        return m.sub(f["persona"])
    own = m.sub(content)
    override = {MAIN: f["charprompt"], POST_HISTORY: f["charinstruction"]}.get(identifier, "")
    if override and not forbid_overrides:
        return m.sub(override, original=own)
    return own


def cut_points(chat: Sequence[ChatLine]) -> list[int]:
    """Where a cut may fall: before a writer's message (so the history still opens as at the greeting), never past
    the last message."""
    return [i for i, x in enumerate(chat) if 0 < i < len(chat) - 1 and x.role == "assistant"]


def fit(
    make: Callable[[int], Built], chat: Sequence[ChatLine], cap: int, block: int, cut: int = 0
) -> Built:
    """The request with the chat cut to fit ``cap`` tokens (TASK-047.6). Under the cap the cut stays where it was
    (``cut``: the game's last one); over it, the oldest exchanges are dropped until the request is ``block`` tokens
    under the cap, so the next cut is that much play away and the history keeps its first message between cuts.
    ``cap`` 0: no cap."""
    points = cut_points(chat)
    cut = max((p for p in points if p <= cut), default=0)
    built = make(cut)
    if not cap or built.tokens <= cap:
        return built
    target = max(cap - block, 0)
    for point in (p for p in points if p > cut):
        if built.tokens <= target:
            break
        built = make(point)
    return built
