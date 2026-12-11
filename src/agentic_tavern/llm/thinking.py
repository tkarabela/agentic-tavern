"""TASK-103: ``thinking`` (how much a model thinks) in the words of each provider and server.

``thinking`` is one of ``settings.THINKING_LEVELS``: "off", or an effort from "minimal" to "max". ``translate`` gives
the request fields that ask for it, which the client merges under the configured ``extra`` (so a hand-written
``extra`` still wins). A level the model has no word for is sent as the nearest one it has, with a note.

| Provider / server | off | an effort |
|---|---|---|
| anthropic | ``thinking.type`` "disabled" ("between_tools" on Sonnet 5.5); the lowest effort where thinking cannot be turned off (Opus 5.5, Fable, Mythos) | ``thinking.type`` "adaptive", ``output_config.effort`` (low ... max) |
| openrouter | ``reasoning.enabled`` false | ``reasoning.effort`` (minimal ... xhigh) |
| opencode-go | ``thinking.type`` "disabled" | ``reasoning_effort`` |
| llama.cpp, vLLM | ``chat_template_kwargs.enable_thinking`` false | ``enable_thinking`` true and ``reasoning_effort`` (a template without levels ignores it) |
| LiteLLM | ``thinking.type`` "disabled" | ``reasoning_effort``; each listed in ``allowed_openai_params`` |
| KoboldCpp | ``chat_template_kwargs.enable_thinking`` false | ``reasoning_effort`` (as SillyTavern sends it) |
| any other | ``reasoning_effort`` "none" | ``reasoning_effort`` (OpenAI's names) |

``thinking_levels`` (per model) renames the effort sent, for a model with names of its own (Qwen3.8: low, medium,
xhigh).
"""

import re
from dataclasses import dataclass, field

from agentic_tavern.settings import (
    ANTHROPIC,
    OPENCODE_GO,
    OPENROUTER,
    THINKING_LEVELS,
)

OFF = "off"
EFFORTS = THINKING_LEVELS[1:]  # minimal ... max, least to most

# The efforts each provider has words for (a level outside them goes to the nearest one in the list)
_ANTHROPIC_EFFORTS = ("low", "medium", "high", "xhigh", "max")
_OPENROUTER_EFFORTS = ("minimal", "low", "medium", "high", "xhigh")
# Claude models whose thinking cannot be turned off (``{type: "disabled"}`` is refused): the lowest effort stands in
_ANTHROPIC_ALWAYS_THINKS = re.compile(r"claude-(?:opus-5-5|fable|mythos)")
# Claude models that turn thinking off with ``between_tools`` (``disabled`` is refused)
_ANTHROPIC_BETWEEN_TOOLS = re.compile(r"claude-sonnet-5-5")


@dataclass(frozen=True)
class Thinking:
    """What a stage asked for and what is sent for it."""

    asked: str  # the configured level ("" when none: nothing is sent)
    sent: str = ""  # the level the request asks for ("" when nothing is sent)
    fields: dict = field(default_factory=dict)  # the request fields (sent in extra_body)
    note: str = ""  # why ``sent`` differs from ``asked``, or how the fields were chosen

    @property
    def label(self) -> str:
        """For the trace: the level asked, and the one sent where it differs."""
        if not self.asked:
            return ""
        return self.asked if self.sent == self.asked else f"{self.asked} (sent {self.sent})"


def _nearest(level: str, offered: tuple[str, ...]) -> str:
    """``level``, or the effort in ``offered`` nearest to it (the higher one on a tie)."""
    if level in offered:
        return level
    rank = EFFORTS.index(level)
    return min(offered, key=lambda e: (abs(EFFORTS.index(e) - rank), -EFFORTS.index(e)))


def _effort(level: str, offered: tuple[str, ...] | None, names: dict) -> tuple[str, str, str]:
    """The effort sent for ``level``: the nearest offered (all when ``offered`` is None), then renamed by
    ``names``. Returns (the level it stands for, the name sent, a note)."""
    sent = _nearest(level, offered) if offered else level
    note = f"{level} is not offered; nearest {sent}" if sent != level else ""
    return sent, names.get(sent, sent), note


def translate(
    level: str | None,
    *,
    provider: str,
    model: str,
    server: str = "",
    names: dict | None = None,
    offered: tuple[str, ...] = (),
    mandatory: bool = False,
) -> Thinking:
    """The request fields for ``level`` on ``model`` (``server``: what answers an openai-compatible endpoint;
    ``offered``: the efforts the model takes and ``mandatory``: its thinking cannot be turned off, when its
    provider's model list says so)."""
    if not level:
        return Thinking("")
    names = names or {}
    if provider == ANTHROPIC:
        return _anthropic(level, model, names)
    if provider == OPENROUTER:
        efforts = tuple(e for e in EFFORTS if e in offered) or _OPENROUTER_EFFORTS
        if level == OFF and not mandatory:
            return Thinking(level, OFF, {"reasoning": {"enabled": False}})
        if (
            level == OFF
        ):  # the provider refuses to turn it off ("Reasoning is mandatory"): the least it takes
            sent, name, _ = _effort(efforts[0], efforts, names)
            note = f"{model} cannot turn thinking off; lowest effort instead"
            return Thinking(level, sent, {"reasoning": {"effort": name}}, note)
        sent, name, note = _effort(level, efforts, names)
        return Thinking(level, sent, {"reasoning": {"effort": name}}, note)
    if provider == OPENCODE_GO:
        return _litellm_style(level, names, allowed=False, offered=offered)
    return _server(level, server, names)


def _anthropic(level: str, model: str, names: dict) -> Thinking:
    if level == OFF:
        if _ANTHROPIC_ALWAYS_THINKS.search(model):
            sent, name, _ = _effort("low", _ANTHROPIC_EFFORTS, names)
            return Thinking(
                level,
                sent,
                {"thinking": {"type": "adaptive"}, "output_config": {"effort": name}},
                f"{model} cannot turn thinking off; lowest effort instead",
            )
        kind = "between_tools" if _ANTHROPIC_BETWEEN_TOOLS.search(model) else "disabled"
        return Thinking(level, OFF, {"thinking": {"type": kind}})
    sent, name, note = _effort(level, _ANTHROPIC_EFFORTS, names)
    return Thinking(
        level, sent, {"thinking": {"type": "adaptive"}, "output_config": {"effort": name}}, note
    )


def _litellm_style(
    level: str, names: dict, *, allowed: bool, offered: tuple[str, ...] = ()
) -> Thinking:
    """``thinking`` / ``reasoning_effort`` in the OpenAI request, as opencode go takes them; through LiteLLM each
    must also be listed in ``allowed_openai_params``."""
    if level == OFF:
        fields: dict = {"thinking": {"type": "disabled"}}
        if allowed:
            fields["allowed_openai_params"] = ["thinking"]
        return Thinking(level, OFF, fields)
    efforts = tuple(e for e in offered if e in EFFORTS) or None
    sent, name, note = _effort(level, efforts, names)
    fields = {"reasoning_effort": name}
    if allowed:
        fields["allowed_openai_params"] = ["reasoning_effort"]
    return Thinking(level, sent, fields, note)


def _server(level: str, server: str, names: dict) -> Thinking:
    if server == "litellm":
        return _litellm_style(level, names, allowed=True)
    if server in ("llama.cpp", "vllm"):
        if level == OFF:
            return Thinking(level, OFF, {"chat_template_kwargs": {"enable_thinking": False}})
        sent, name, note = _effort(level, None, names)
        return Thinking(
            level,
            sent,
            {"chat_template_kwargs": {"enable_thinking": True, "reasoning_effort": name}},
            note,
        )
    if server == "koboldcpp":
        if level == OFF:
            return Thinking(level, OFF, {"chat_template_kwargs": {"enable_thinking": False}})
        sent, name, note = _effort(level, None, names)
        return Thinking(level, sent, {"reasoning_effort": name}, note)
    # an unrecognised server: OpenAI's own words
    blind = "" if server else "server not recognised: sent in OpenAI's words"
    if level == OFF:
        return Thinking(level, OFF, {"reasoning_effort": "none"}, blind)
    sent, name, note = _effort(level, None, names)
    return Thinking(
        level, sent, {"reasoning_effort": name}, "; ".join(n for n in (note, blind) if n)
    )
