"""A model's context size, and whether a request's prompt was cut to fit it.

The OpenAI API has no field for the context size, so ``probe_context`` asks the backend-specific endpoints:

- vLLM:      ``GET /v1/models`` → ``data[].max_model_len``
- KoboldCpp: ``GET /api/extra/true_max_context_length`` → ``value``
- llama.cpp: ``GET /props`` → ``default_generation_settings.n_ctx`` (KoboldCpp emulates it too). A llama-server
  router (``--models-preset``; its ``/props`` says ``"role": "router"`` and ``n_ctx: 0``) runs each model as a child
  process, so the size comes from the model's launch arguments in ``GET /v1/models`` → ``data[].status.args``.
  ``/props?model=`` would answer too, but it makes the router load that model, evicting the one in use.
- LiteLLM:   ``GET /model/info`` → ``data[].model_info.max_input_tokens``. This comes from LiteLLM's model database
  or the proxy config's ``model_info``, not from the backend, so it is null for aliases LiteLLM does not know and
  only as accurate as the config for a local backend behind the proxy.

Servers differ on an oversized prompt: vLLM and llama.cpp reject it (HTTP 400), but KoboldCpp (and Ollama) silently
drop its start and keep ``context - max_tokens`` tokens: the system prompt goes first. ``cut_warning`` catches that
from the token count the server reports.
"""

import json
import re
import urllib.request
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

PROBE_TIMEOUT_S = 5
USER_AGENT = "AgenticTavern"  # sent with every request to an OpenAI-compatible endpoint (here and in ``client``)
# What the engine's prompts need (README "Models"; devel/docs/experiments/0.3.0-long-games.md). Group cards want 32k.
RECOMMENDED_CONTEXT = 16_000
# English prompts measured ~4.2 chars/token (Gemma tokenizer). A cut is flagged when the server counts fewer than
# CUT_RATIO of the estimate: a false alarm would need ~6.7 chars/token, which no tokenizer reaches on English text.
CHARS_PER_TOKEN = 4
TOKENS_PER_MESSAGE = 4  # chat-template overhead
CUT_RATIO = 0.6
MIN_ESTIMATE = 500  # below this the template overhead makes the estimate too rough to judge

_OVERFLOW = re.compile(
    r"context (?:length|window|size)|maximum context|exceeds the available context|prompt is too long"
    r"|too many tokens|ContextWindowExceeded",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class ContextInfo:
    tokens: int
    source: str  # where the number came from, for display


def _get_json(url: str, api_key: str) -> object:
    if not url.startswith(("http://", "https://")):
        return None
    request = urllib.request.Request(  # noqa: S310 - scheme checked above; URL is the configured endpoint
        url,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Accept": "application/json",
            "User-Agent": USER_AGENT,
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=PROBE_TIMEOUT_S) as response:  # noqa: S310 - as above
            return json.loads(response.read())
    except (
        OSError,
        ValueError,
    ):  # unreachable, HTTP error (URLError/HTTPError are OSErrors), not JSON
        return None


def _entry(body: object, key: str, model: str) -> dict:
    """The ``data[]`` entry for ``model``, or the only entry when the server lists just one."""
    data = body.get("data") if isinstance(body, dict) else None
    entries = [d for d in data if isinstance(d, dict)] if isinstance(data, list) else []
    match = next((d for d in entries if d.get(key) == model), None)
    return match or (entries[0] if len(entries) == 1 else {})


def _get(value: object, *keys: str) -> object:
    for key in keys:
        value = value.get(key) if isinstance(value, dict) else None
    return value


_PROBES: tuple[tuple[str, str, Callable[[object, str], object]], ...] = (
    ("vLLM /v1/models", "{v1}/models", lambda b, m: _entry(b, "id", m).get("max_model_len")),
    ("KoboldCpp", "{root}/api/extra/true_max_context_length", lambda b, _: _get(b, "value")),
    (
        "llama.cpp /props",
        "{root}/props",
        lambda b, _: _get(b, "default_generation_settings", "n_ctx") or _get(b, "n_ctx"),
    ),
    (
        "LiteLLM /model/info",
        "{root}/model/info",
        lambda b, m: _get(_entry(b, "model_name", m), "model_info", "max_input_tokens"),
    ),
)


def _arg(args: list, *names: str) -> str | None:
    """The value after the last of ``names`` in a command line."""
    value = None
    for i, a in enumerate(args[:-1]):
        if a in names:
            value = args[i + 1]
    return value


def _router_slot_context(body: object, model: str) -> int | None:
    """Per-slot context of ``model`` on a llama-server router, from its launch arguments in ``/v1/models``."""
    data = body.get("data") if isinstance(body, dict) else None
    entries = [d for d in data if isinstance(d, dict)] if isinstance(data, list) else []
    entry = next(
        (d for d in entries if model == d.get("id") or model in (d.get("aliases") or [])), None
    )
    args = _get(entry, "status", "args")
    if not isinstance(args, list):
        return None
    args = [str(a) for a in args]
    try:
        per_slot = _arg(args, "--kv-unified-per-slot")
        if per_slot is not None:
            return int(per_slot)
        ctx = _arg(args, "--ctx-size", "-c")
        # 0 or absent means the model's training context, which the arguments don't show
        if ctx is None or int(ctx) <= 0:
            return None
        # llama.cpp splits a non-unified KV cache evenly across the slots; a unified one lets any slot use all of it
        parallel = 1 if "--kv-unified" in args else int(_arg(args, "--parallel", "-np") or 1)
        return int(ctx) // max(parallel, 1)
    except ValueError:
        return None


def probe_context(base_url: str, api_key: str, model: str) -> ContextInfo | None:
    """Ask the server how much context ``model`` has (blocking; None when no known endpoint answers)."""
    v1 = base_url.rstrip("/")
    root = v1.removesuffix("/v1")
    for source, template, extract in _PROBES:
        body = _get_json(template.format(v1=v1, root=root), api_key)
        if body is None:
            continue
        if source == "llama.cpp /props" and _get(body, "role") == "router":
            value = _router_slot_context(_get_json(f"{v1}/models", api_key), model)
            if isinstance(value, int) and value > 0:
                return ContextInfo(value, "llama.cpp router /v1/models")
            continue
        value = extract(body, model)
        if isinstance(value, int) and not isinstance(value, bool) and value > 0:
            return ContextInfo(value, source)
    return None


def probe_server(base_url: str, api_key: str) -> str:
    """Which server answers an OpenAI-compatible ``base_url`` (blocking), for how ``thinking`` is sent (TASK-103):
    one of ``settings.SERVERS``, "openai" when none of the others answers. KoboldCpp is asked first, since it
    also answers llama.cpp's ``/props``."""
    v1 = base_url.rstrip("/")
    root = v1.removesuffix("/v1")
    if _get(_get_json(f"{root}/api/extra/version", api_key), "result") == "KoboldCpp":
        return "koboldcpp"
    props = _get_json(f"{root}/props", api_key)
    if isinstance(props, dict) and ("default_generation_settings" in props or "role" in props):
        return "llama.cpp"
    if isinstance(_get(_get_json(f"{root}/model/info", api_key), "data"), list):
        return "litellm"
    models = _get(_get_json(f"{v1}/models", api_key), "data")
    if isinstance(models, list) and any(
        isinstance(m, dict) and "max_model_len" in m for m in models
    ):
        return "vllm"
    return "openai"


@dataclass(frozen=True)
class ListedModel:
    """What a hosted provider's model list says about one model (TASK-103)."""

    context: ContextInfo | None = None
    # the reasoning efforts it takes, when the list says
    efforts: tuple[str, ...] = ()
    # its thinking cannot be turned off (OpenRouter's ``reasoning.mandatory``)
    mandatory: bool = False


def probe_listed_model(base_url: str, api_key: str, model: str, provider: str) -> ListedModel:
    """``model``'s entry in a hosted provider's model list (blocking, TASK-103): its context (OpenRouter's
    ``context_length``, Anthropic's ``max_input_tokens``, opencode go's ``limit.context``), the reasoning
    efforts it takes (opencode go's ``capabilities.reasoning.effort``, OpenRouter's ``reasoning.supported_efforts``)
    and whether its thinking can be turned off (OpenRouter's ``reasoning.mandatory``)."""
    v1 = base_url.rstrip("/")
    if provider == "anthropic":
        entry = _get_json_headers(
            f"{v1}/v1/models/{model}",
            {"x-api-key": api_key, "anthropic-version": "2023-06-01"},
        )
        value = _get(entry, "max_input_tokens")
    else:
        entry = _entry(_get_json(f"{v1}/models", api_key), "id", model)
        value = (
            entry.get("context_length")
            or _get(entry, "top_provider", "context_length")
            or _get(entry, "limit", "context")
        )
    efforts = _get(entry, "capabilities", "reasoning", "effort") or _get(
        entry, "reasoning", "supported_efforts"
    )
    return ListedModel(
        ContextInfo(value, f"{provider} model list")
        if isinstance(value, int) and not isinstance(value, bool) and value > 0
        else None,
        tuple(e for e in efforts if isinstance(e, str)) if isinstance(efforts, list) else (),
        _get(entry, "reasoning", "mandatory") is True,
    )


def _get_json_headers(url: str, headers: dict[str, str]) -> object:
    request = urllib.request.Request(  # noqa: S310 - the configured endpoint (https)
        url, headers={**headers, "Accept": "application/json", "User-Agent": USER_AGENT}
    )
    try:
        with urllib.request.urlopen(request, timeout=PROBE_TIMEOUT_S) as response:  # noqa: S310 - as above
            return json.loads(response.read())
    except OSError, ValueError:
        return None


def estimate_tokens(messages: Sequence[Mapping[str, object]]) -> int:
    chars = sum(len(str(m.get("content") or "")) for m in messages)
    return chars // CHARS_PER_TOKEN + TOKENS_PER_MESSAGE * len(messages)


def cut_warning(
    *, prompt_tokens: int | None, max_tokens: int, estimate: int, context: int | None
) -> str:
    """How the server cut the prompt (empty if it looks whole), judged from the prompt tokens it reports."""
    if prompt_tokens is None:
        return ""
    if context and prompt_tokens + max_tokens >= context:
        # A server that rejects oversized prompts never gets here, so this one kept context - max_tokens.
        return (
            f"kept {prompt_tokens} of about {estimate} prompt tokens "
            f"(context {context} - max_tokens {max_tokens})"
        )
    if estimate >= MIN_ESTIMATE and prompt_tokens < estimate * CUT_RATIO:
        return f"counted only {prompt_tokens} of about {estimate} prompt tokens sent (likely cut)"
    return ""


def is_overflow_error(message: str) -> bool:
    """A server's error for a prompt longer than its context (vLLM, llama.cpp, LiteLLM, OpenAI wordings)."""
    return bool(_OVERFLOW.search(message))
