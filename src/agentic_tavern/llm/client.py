"""One model role's client: structured JSON calls (planner) and streamed prose calls (writer) against an
OpenAI-compatible endpoint, with retries and trace capture; its online check and context size."""

import asyncio
import inspect
import json
import logging
import re
import time
import types
import typing
from enum import Enum
from typing import Any, Literal, cast, get_args, get_origin
from urllib.parse import urlsplit

from openai import (
    APIConnectionError,
    APIStatusError,
    AsyncOpenAI,
    AuthenticationError,
    NotFoundError,
    PermissionDeniedError,
)
from pydantic import BaseModel, ValidationError
from pydantic.json_schema import SkipJsonSchema

from agentic_tavern.settings import ANTHROPIC, OPENAI_COMPATIBLE, OPENCODE_GO

from . import speculation as S
from .anthropic_api import AnthropicTransport
from .context import (
    CHARS_PER_TOKEN,
    RECOMMENDED_CONTEXT,
    USER_AGENT,
    ContextInfo,
    cut_warning,
    estimate_tokens,
    is_overflow_error,
    probe_context,
    probe_listed_model,
    probe_server,
)
from .status import OnlineStatus
from .thinking import OFF, Thinking, translate
from .trace import LLMCall

if typing.TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Mapping, Sequence

    from openai.types import CompletionUsage
    from openai.types.chat import ChatCompletionMessageParam

    from agentic_tavern.settings import LLMConfig

    from .status import ModelInfo, RoleStatus

log = logging.getLogger(__name__)

MAX_TOKENS = 16000  # a structured answer's cap on a large context, thinking included
# On a small context the cap is this share of it, so the prompt keeps the rest: on 32k a planner call reserves 8k, not
# 16k. The longest local Gemma 4 31B planner answer in the archives, thinking included, was 6.9k (TASK-049).
CONTEXT_SHARE = 4
# A prose answer whose visible text is under half its tokens, with at least this many tokens unaccounted for, spent
# them out of sight (thinking): its cut or empty answer says so (TASK-049.3).
HIDDEN_TOKENS = 200
HIDDEN_NOTE = "the model may be thinking (check the writer's thinking switch)"
TIMEOUT_S = 240
STATUS_TIMEOUT_S = 5.0  # the online check (GET /models)
LISTED_MODELS = 3  # model ids quoted when the configured one is not among them

# Session headers a gateway can read to keep one conversation on the replica that holds its prompt cache:
# ``x-session-id`` is what OpenRouter and Vercel AI Gateway use, and LiteLLM's fallback pattern matches any
# ``x-<vendor>-session-id`` (at least 8 characters of letters, digits, hyphens or underscores).
SESSION_HEADER = "x-session-id"
VENDOR_SESSION_HEADER = "x-tavern-session-id"
OPENCODE_SESSION_HEADER = (
    "x-opencode-session"  # opencode go's own, for its routing and prompt cache (TASK-103)
)
# TASK-103.4: a stage asked for no thinking whose answer still thought is warned about: from this many reasoning
# tokens the server reported (0 wherever "off" was honoured, 2026-12-11), or from this many tokens that did not
# reach the text when it reports none (Claude hides its thinking; the estimate is off by ~50 on a short answer)
THINKING_LEAK_REPORTED = 20
THINKING_LEAK_HIDDEN = 200
# What a gateway accepts as a session id (LiteLLM, opencode go: ``^[A-Za-z0-9_-]{8,}$``). An id it rejects is
# dropped, and a provider that requires one then refuses the request (opencode go: MissingSessionID).
SESSION_ID_MIN = 8
_NOT_SESSION_CHAR = re.compile(r"[^A-Za-z0-9_-]")


def session_id(session: str) -> str:
    """``session`` as a gateway accepts it: other characters become ``-``, and a short id is padded with ``_``."""
    return _NOT_SESSION_CHAR.sub("-", session).ljust(SESSION_ID_MIN, "_")


def session_headers(session: str | None) -> dict[str, str]:
    """Headers that pin one conversation's calls to the server holding its prompt cache."""
    if not session:
        return {}
    sid = session_id(session)
    return {SESSION_HEADER: sid, VENDOR_SESSION_HEADER: sid}


def schema_hint(model: type[BaseModel], indent: int = 0) -> str:
    """Render a pydantic model as a commented JSON skeleton the LLM can fill in."""
    pad = "  " * (indent + 1)
    lines = ["{"]
    # a field kept out of the JSON schema is kept out of the skeleton too: the engine fills it, or a variant of the
    # model shows it (TASK-034: ``models.DatedMilestone``)
    items = [
        (name, field)
        for name, field in model.model_fields.items()
        if not any(isinstance(m, SkipJsonSchema) for m in field.metadata)  # pyrefly: ignore[invalid-argument] - a class at runtime, typed as an Annotated alias
    ]
    for i, (name, field) in enumerate(items):
        value = _type_hint(field.annotation, indent + 1)
        comma = "," if i < len(items) - 1 else ""
        comment = f"  // {field.description}" if field.description else ""
        lines.append(f'{pad}"{name}": {value}{comma}{comment}')
    lines.append("  " * indent + "}")
    return "\n".join(lines)


def _type_hint(annotation: object, indent: int) -> str:
    origin = get_origin(annotation)
    if origin is Literal:
        return " | ".join(json.dumps(a) for a in get_args(annotation))
    if isinstance(annotation, type) and issubclass(annotation, Enum):
        return " | ".join(json.dumps(m.value) for m in annotation)
    if origin in (list, list):
        (inner,) = get_args(annotation)
        return f"[{_type_hint(inner, indent)}, ...]"
    if origin in (typing.Union, types.UnionType):
        args = [a for a in get_args(annotation) if a is not type(None)]
        return _type_hint(args[0], indent)
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return schema_hint(annotation, indent)
    scalars: dict[object, str] = {
        str: '"string"',
        int: "integer",
        float: "number",
        bool: "boolean",
    }
    return scalars.get(annotation, '"string"')


def json_schema(model: type[BaseModel], require: tuple[str, ...] = ()) -> dict:
    """``model`` as a JSON schema for ``response_format: json_schema`` (``[planner] response_format``): no extra
    properties, and the ``require`` paths non-empty (``minItems`` / ``minLength`` 1, and required in their object).
    Other fields with a default stay optional: E1 found a schema forcing every field filled made the director's
    answers slightly worse (devel/docs/experiments/0.4.x-e1-schema-checks-budget.md)."""
    schema = model.model_json_schema()
    defs = schema.get("$defs", {})

    def resolve(node: dict) -> dict:
        while "$ref" in node:
            node = defs[node["$ref"].split("/")[-1]]
        return node

    def walk(node: object, *, fields: bool = False) -> None:
        """``fields``: ``node`` is a ``properties`` map, whose keys are field names: a field called "title" is kept
        (until 2026-11-18 it was dropped with the annotations, so a schema-bound model could give no title at all:
        devel/docs/experiments/0.4.x-phase0-final-run.md, Gemma's empty chapter, milestone and ending titles)."""
        if isinstance(node, dict):
            if not fields:
                node.pop("title", None)
            if node.get("type") == "object" and "properties" in node:
                node["additionalProperties"] = False
            for k, v in node.items():
                walk(v, fields=k == "properties" and not fields)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(schema)
    for path in require:
        node = schema
        parts = path.split(".")
        for part in parts[:-1]:
            if part.endswith("[]"):  # "arc.milestones[].title": the field of every item
                node = resolve(resolve(node["properties"][part[:-2]])["items"])
            else:
                node = resolve(node["properties"][part])
        node["required"] = list(dict.fromkeys([*node.get("required", []), parts[-1]]))
        leaf = node["properties"][parts[-1]]
        target = resolve(leaf) if "$ref" in leaf else leaf
        if target.get("type") == "array":
            target["minItems"] = 1
        elif target.get("type") == "string":
            target["minLength"] = 1
    return schema


_FENCE = re.compile(r"^\s*```(?:json)?\s*|\s*```\s*$", re.IGNORECASE)


def _extract_json(text: str) -> str:
    text = _FENCE.sub("", text.strip())
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end > start:
        return text[start : end + 1]
    return text


CHECK_FIXES = (
    2  # check fixes at most: the second only when the first broke a rule its answer had kept
)
RULE_KEY_CHARS = (
    40  # a check's message opens with its rule; what follows names the case (quotes, ids)
)


def _rule(problem: str) -> str:
    """Which rule a check message is about, so a fix that breaks another rule shows as new."""
    return problem[:RULE_KEY_CHARS]


def _best[T](checked: list[tuple[T, LLMCall, list[str]]]) -> T:
    """The checked answer with the fewest rule breaks (the earliest on a tie: a fix that only trades one break for
    another is not kept), marked as the call that counts."""
    result, call, problems = min(checked, key=lambda c: len(c[2]))
    call.ok = True
    call.error = "check (kept): " + "; ".join(problems)
    return result


def _lookup(model: BaseModel, path: str) -> object:
    """The value at a dotted ``path``. A ``name[]`` part stands for every item of that list: the path is filled when
    it is filled in each item (an empty list counts as filled; require the list itself to forbid that)."""

    def get(value: object, parts: list[str]) -> object:
        if not parts:
            return value
        part, rest = parts[0], parts[1:]
        if part.endswith("[]"):
            items = getattr(value, part[:-2], None) or []
            return all(get(item, rest) for item in items)
        return get(getattr(value, part, None), rest)

    return get(model, path.split("."))


class LLMError(RuntimeError):
    pass


class LLMConfigError(LLMError):
    """The endpoint refused the request in a way retrying cannot fix (bad credentials, unknown model or URL)."""


# Status errors that mean the configuration is wrong: retrying only burns time (0.3.2 feedback).
_CONFIG_ERRORS = (AuthenticationError, PermissionDeniedError, NotFoundError)
_CONFIG_PROBLEM = {
    401: "authentication failed",
    403: "access denied",
    404: "model or URL not found",
}


JSON_NUDGE = "Use exactly the field names from the structure above and fill every field. Respond with the JSON object now."


def _record_usage(call: LLMCall, usage: CompletionUsage | None) -> None:
    if not usage:
        return
    call.prompt_tokens = usage.prompt_tokens
    call.completion_tokens = usage.completion_tokens
    details = getattr(usage, "prompt_tokens_details", None)
    call.cached_tokens = getattr(details, "cached_tokens", None) if details else None
    reasoning = getattr(getattr(usage, "completion_tokens_details", None), "reasoning_tokens", None)
    call.reasoning_tokens = reasoning


# where servers put the reasoning they return apart from the answer: llama.cpp, DeepSeek and LiteLLM use
# ``reasoning_content``, OpenRouter ``reasoning`` (the SDK keeps unknown fields as attributes)
_REASONING_FIELDS = ("reasoning_content", "reasoning")


def _reasoning_text(part: object) -> str:
    """The reasoning in a message or a stream delta, or ""."""
    for name in _REASONING_FIELDS:
        value = getattr(part, name, None)
        if isinstance(value, str) and value:
            return value
    return ""


def _note_reasoning(call: LLMCall, text: str) -> None:
    """Keep ``text`` on ``call``; count its tokens when the server reported no count (TASK-049.4)."""
    call.reasoning = text
    if text and call.reasoning_tokens is None:
        call.reasoning_tokens = -(-len(text) // CHARS_PER_TOKEN)
        call.reasoning_estimated = True


_LABEL = re.compile(
    r"^\s*(?:\*\*)?(?:narrator|narration|gm|game master)(?:\*\*)?\s*:\s*", re.IGNORECASE
)
_SENTENCE_END = re.compile(r"""[.!?…*"”')\]](?=\s|$)""")


def structured_max_tokens(context: int | None) -> int:
    """A structured answer's cap: ``MAX_TOKENS``, or ``CONTEXT_SHARE``'s share of a context too small for it."""
    return min(MAX_TOKENS, context // CONTEXT_SHARE) if context and context > 0 else MAX_TOKENS


def hidden_thinking(completion_tokens: int | None, text: str) -> str:
    """A note when most of a prose answer's tokens did not reach its text (the model thought out of sight), else
    "". The text is counted as the engine estimates tokens (characters / 4)."""
    if not completion_tokens:
        return ""
    shown = len(text) // CHARS_PER_TOKEN
    if shown * 2 > completion_tokens or completion_tokens - shown < HIDDEN_TOKENS:
        return ""
    return f"{completion_tokens} tokens generated, {f'about {shown}' if shown else 'none'} as text: {HIDDEN_NOTE}"


def clean_prose(text: str, *, truncated: bool = False) -> str:
    """Tidy writer output: drop a leading speaker label, trim a sentence cut off by max_tokens."""
    text = _LABEL.sub("", text.strip()).strip()
    if truncated:
        ends = list(_SENTENCE_END.finditer(text))
        if ends and ends[-1].end() > len(text) * 0.5:
            text = text[: ends[-1].end()]
    return text.strip()


def _deep_merge(base: dict, override: dict) -> dict:
    out = dict(base)
    for k, v in override.items():
        out[k] = (
            _deep_merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
        )
    return out


def _error_text(exc: Exception) -> str:
    text = f"{type(exc).__name__}: {exc}"
    return f"prompt too long for the model's context - {text}" if is_overflow_error(text) else text


class LLMClient:
    def __init__(self, config: LLMConfig) -> None:
        self.config = config
        self._client = AsyncOpenAI(
            api_key=config.api_key,
            base_url=config.base_url,
            timeout=config.timeout or TIMEOUT_S,
            default_headers={"User-Agent": USER_AGENT},  # replaces the SDK's "AsyncOpenAI/Python …"
        )
        # TASK-103: Anthropic's Messages API, behind the same seam (``_create``) as the OpenAI client
        self._anthropic = (
            AnthropicTransport(
                api_key=config.api_key,
                base_url=config.base_url,
                timeout=config.timeout or TIMEOUT_S,
                headers={"User-Agent": USER_AGENT},
            )
            if config.provider == ANTHROPIC
            else None
        )
        # TASK-103: the server behind an openai-compatible endpoint, for how ``thinking`` is sent ("" until asked)
        self.server = config.server
        self.efforts: tuple[
            str, ...
        ] = ()  # the efforts the model takes, when its provider lists them
        self._listed = False  # the hosted provider's model list has been read
        self.mandatory = False  # the list says the model's thinking cannot be turned off
        self._thinking_checked: set[str] = (
            set()
        )  # stages whose first answer TASK-103.4 has looked at
        self.host = urlsplit(config.base_url).netloc.rpartition("@")[
            2
        ]  # for the call records; no credentials
        self.context: ContextInfo | None = (
            ContextInfo(config.context, "tavern.toml") if config.context else None
        )
        self._probed = config.context is not None
        self._probe_lock = asyncio.Lock()
        # the stages that run on another model ([<role>.roles.<stage>] use = "<alias>", TASK-008): one client per
        # alias, built by ``_route_client`` (a replay answers them from its cassette too)
        by_alias: dict[str, LLMClient] = {}
        self.routes: dict[str, LLMClient] = {}
        for stage, cfg in config.routes.items():
            if cfg.alias not in by_alias:
                by_alias[cfg.alias] = self._route_client(cfg)
            self.routes[stage] = by_alias[cfg.alias]

    def _route_client(self, config: LLMConfig) -> LLMClient:
        """The client of a model some stages are routed to."""
        return LLMClient(config)

    def routed(self) -> list[LLMClient]:
        """The clients of the models this role's stages are routed to, each once."""
        return list({id(c): c for c in self.routes.values()}.values())

    def for_stage(self, stage: str) -> LLMClient:
        """The client that serves ``stage``: its route, else this one."""
        return self.routes.get(stage, self)

    async def detect_context(self) -> ContextInfo | None:
        """The server's context size, asked once per process (tavern.toml ``context`` skips the question); the
        routed models' too."""
        if self.routes:
            await asyncio.gather(*(c.detect_context() for c in self.routed()))
        async with self._probe_lock:
            cfg = self.config
            if not self._probed and cfg.provider == OPENAI_COMPATIBLE:
                self.context = await asyncio.to_thread(
                    probe_context, cfg.base_url, cfg.api_key, cfg.model
                )
                self._probed = True
            if cfg.provider != OPENAI_COMPATIBLE and not self._listed:
                # a hosted provider says it in its model list (TASK-103), with the efforts the model takes
                listed = await asyncio.to_thread(
                    probe_listed_model, cfg.base_url, cfg.api_key, cfg.model, cfg.provider
                )
                if not self._probed:
                    self.context, self._probed = listed.context, True
                self.efforts, self.mandatory = listed.efforts, listed.mandatory
                self._listed = True
            await self._detect_server()
        return self.context

    async def _detect_server(self) -> None:
        """Ask which server answers an openai-compatible endpoint, once, when the settings do not say (TASK-103)."""
        cfg = self.config
        if self.server or cfg.provider != OPENAI_COMPATIBLE or not self._wants_server():
            return
        self.server = await asyncio.to_thread(probe_server, cfg.base_url, cfg.api_key)

    def _wants_server(self) -> bool:
        """Whether any stage on this model asks for a thinking level (the only use of the server's kind)."""
        cfg = self.config
        return bool(cfg.thinking) or any(
            isinstance(r, dict) and r.get("thinking") for r in cfg.roles.values()
        )

    def thinking_for(self, stage: str) -> Thinking:
        """``thinking`` for ``stage`` (its role table's, else the model's) in this provider's words (TASK-103)."""
        cfg = self.config
        level = (cfg.roles.get(stage) or {}).get("thinking") or cfg.thinking
        return translate(
            level,
            provider=cfg.provider,
            model=cfg.model,
            server=self.server,
            names=cfg.thinking_levels,
            offered=self.efforts,
            mandatory=self.mandatory,
        )

    def _check_thinking(self, call: LLMCall, stage: str, text: str) -> None:
        """TASK-103.4: once per stage, warn when a stage asked for no thinking and its answer still thought (the
        reasoning tokens, or the tokens that did not reach the text when the provider hides its thinking)."""
        if stage in self._thinking_checked or call.completion_tokens is None:
            return
        self._thinking_checked.add(stage)
        thinking = self.thinking_for(stage)
        if thinking.sent != OFF:
            return
        thought, floor = call.reasoning_tokens, THINKING_LEAK_REPORTED
        if thought is None:
            thought, floor = (
                call.completion_tokens - len(text) // CHARS_PER_TOKEN,
                THINKING_LEAK_HIDDEN,
            )
        if thought >= floor:
            log.warning(
                "%s, stage %s: thinking = %r, but the answer spent about %d tokens thinking; the model or server "
                "may not take %s (set the stage's extra, or report it)",
                self.label,
                stage,
                thinking.asked,
                thought,
                json.dumps(thinking.fields),
            )

    def _check_cut(
        self, call: LLMCall, messages: Sequence[Mapping[str, object]], max_tokens: int
    ) -> None:
        call.context_warning = cut_warning(
            prompt_tokens=call.prompt_tokens,
            max_tokens=max_tokens,
            estimate=estimate_tokens(messages),
            context=self.context.tokens if self.context else None,
        )

    def config_error(self, exc: APIStatusError) -> LLMConfigError:
        """A readable error naming the role, endpoint and config source that refused the request."""
        cfg = self.config
        problem = _CONFIG_PROBLEM.get(exc.status_code, "request refused")
        return LLMConfigError(
            f"{cfg.role} ({cfg.model} @ {cfg.base_url}, from {cfg.source or 'config'}): {problem} "
            f"({exc.status_code}) — check the {cfg.role} settings; {type(exc).__name__}: {exc}"[
                :1000
            ]
        )

    async def check_status(self) -> RoleStatus:
        """Is the endpoint online and does it accept our key? One cheap GET /models, no retries. With routed
        stages, their models are checked too, and the first that is not ok is the role's status, naming them.

        status: ok | auth_error | unreachable | error.
        """
        if not self.routes:
            return await self.check_endpoint()
        routed = self.routed()
        own, *others = await asyncio.gather(
            self.check_endpoint(), *(c.check_endpoint() for c in routed)
        )
        for sub, status in zip(routed, others, strict=True):
            if status["status"] != OnlineStatus.OK:
                stages = ", ".join(s for s, c in self.routes.items() if c is sub)
                where = f"[models.{sub.config.alias}] ({stages})"
                return {"status": status["status"], "message": f"{where}: {status['message']}"}
        return own

    async def check_endpoint(self) -> RoleStatus:
        client = self._client.with_options(timeout=STATUS_TIMEOUT_S, max_retries=0)
        try:
            if self._anthropic is not None:
                ids = set(await self._anthropic.model_ids())
            else:
                ids = {m.id for m in (await client.models.list()).data}
        except (AuthenticationError, PermissionDeniedError) as exc:
            return {"status": OnlineStatus.AUTH_ERROR, "message": self.config_error(exc).args[0]}
        except NotFoundError:
            return {"status": OnlineStatus.OK, "message": "reachable (the server lists no models)"}
        except APIConnectionError as exc:  # includes timeouts
            return {
                "status": OnlineStatus.UNREACHABLE,
                "message": f"{self.config.base_url}: {type(exc).__name__}: {exc}",
            }
        except Exception as exc:  # noqa: BLE001 - any other failure is reported, not raised
            return {"status": OnlineStatus.ERROR, "message": f"{type(exc).__name__}: {exc}"[:500]}
        if ids and self.config.model not in ids:
            listed = ", ".join(sorted(ids)[:LISTED_MODELS]) + (
                " …" if len(ids) > LISTED_MODELS else ""
            )
            return {
                "status": OnlineStatus.OK,
                "message": f"online{self._kind()}; the server lists {listed}, not '{self.config.model}' "
                "(fine for a server that runs a single model)",
            }
        return {"status": OnlineStatus.OK, "message": f"online{self._kind()}"}

    def _kind(self) -> str:
        """The provider, and the server behind an openai-compatible one once known, for the status (TASK-103)."""
        cfg = self.config
        if cfg.provider != OPENAI_COMPATIBLE:
            return f" ({cfg.provider})"
        return f" ({self.server})" if self.server else ""

    def describe(self) -> ModelInfo:
        ctx = self.context
        info: ModelInfo = {
            "model": self.config.model,
            "source": self.config.source,
            "context": ctx.tokens if ctx else None,
            "context_source": ctx.source if ctx else "",
            "context_low": bool(ctx and ctx.tokens < RECOMMENDED_CONTEXT),
            "recommended_context": RECOMMENDED_CONTEXT,
        }
        if self.routes:
            described = {id(c): c.describe() for c in self.routed()}
            info["routes"] = {stage: described[id(c)] for stage, c in self.routes.items()}
        return info

    def structured_max_tokens(self) -> int:
        """The default cap of this client's structured answers, from its context (before per-role overrides)."""
        return structured_max_tokens(self.context.tokens if self.context else None)

    @property
    def label(self) -> str:
        return f"{self.config.role}: {self.config.model}"

    def params(
        self, stage: str, temperature: float, max_tokens: int, *, session: str | None = None
    ) -> dict[str, Any]:
        """Request parameters for ``stage``: caller defaults < model config < per-role overrides.

        ``session`` adds a ``prompt_cache_key`` per stage (``<session>-<stage>``, in the session id's own
        characters), so each stage's traffic finds its own warm prefix cache; a ``prompt_cache_key`` set in the
        config's ``extra`` wins over the generated one.
        """
        cfg = self.config
        role = cfg.roles.get(stage) or {}
        extra = _deep_merge(cfg.extra, role.get("extra") or {})
        # TASK-103: ``thinking`` in the provider's words, under what ``extra`` says (a hand-written extra wins)
        if fields := self.thinking_for(stage).fields:
            extra = _deep_merge(fields, extra)
        if (
            session and cfg.provider != ANTHROPIC
        ):  # Claude caches by its own cache_control (TASK-103)
            extra = {"prompt_cache_key": session_id(f"{session}-{stage}"), **extra}
        return {
            "temperature": role.get("temperature", temperature),
            "max_tokens": role.get("max_tokens") or cfg.max_tokens or max_tokens,
            **({"extra_body": extra} if extra else {}),
        }

    async def _create(self, call: LLMCall, **request: Any) -> Any:  # noqa: ANN401 - the SDK's completion or stream
        """Send one request (``call``: its record so far). The seam ``llm.replay.ReplayClient`` replaces."""
        del call
        if self._anthropic is not None:
            return await self._anthropic.create(**request)
        return await self._client.chat.completions.create(**request)

    def _headers(self, session: str | None) -> dict[str, str]:
        """The session headers, with opencode go's own (TASK-103)."""
        headers = session_headers(session)
        if session and self.config.provider == OPENCODE_GO:
            headers[OPENCODE_SESSION_HEADER] = headers[SESSION_HEADER]
        return headers

    async def _send(self, call: LLMCall, **request: Any) -> Any:  # noqa: ANN401 - the SDK's completion or stream
        """``_create``, or TASK-084's calls made ahead (``llm.speculation``): the copy's call is sent and kept; the
        real turn's call takes the answer of the one made ahead with the same request, else is sent. A call made
        ahead that failed is sent again."""
        if not request.get("stream"):
            if (spec := S.recording()) is not None:
                return await spec.ahead(call, request, lambda: self._create(call, **request))
            if (spec := S.serving()) is not None and (item := spec.take(request)) is not None:
                try:
                    answer = await item.answer
                except Exception:  # noqa: BLE001 - the call made ahead failed or was dropped: send it as usual
                    return await self._create(call, **request)
                self._adopt(call, item.call)
                spec.taken += 1
                spec.stages_taken.append(call.stage)
                return answer
        return await self._create(call, **request)

    def _adopt(self, call: LLMCall, ahead: LLMCall) -> None:
        """``call`` takes the answer of ``ahead`` (TASK-084): what ``_create`` recorded on it."""
        call.served_model, call.fingerprint = ahead.served_model, ahead.fingerprint

    def _elapsed(self, call: LLMCall, started: float, *, first_token: bool = False) -> float:
        """Seconds since ``started`` (``perf_counter``), for ``call``'s latency or its first token."""
        del call, first_token
        return round(time.perf_counter() - started, 2)

    def _finish(self, call: LLMCall, started: float) -> None:
        """The request has ended, well or badly: record its latency and that it is no longer in flight."""
        call.latency_s = self._elapsed(call, started)
        call.pending = False

    def _note_served(self, call: LLMCall, response: object) -> None:
        """Record on ``call`` which model answered, from a completion or a stream chunk (a later chunk that
        names none keeps what an earlier one gave). ``llm.replay.ReplayClient`` keeps the recorded values."""
        call.served_model = getattr(response, "model", None) or call.served_model
        call.fingerprint = getattr(response, "system_fingerprint", None) or call.fingerprint

    async def prose(
        self,
        *,
        stage: str,
        label: str,
        messages: list[dict],
        trace: list[LLMCall],
        on_delta: Callable[[str], None] | None = None,
        temperature: float = 0.9,
        max_tokens: int = 700,
        stop: tuple[str, ...] = (),
        retries: int = 1,
        session: str | None = None,
        sampling: Mapping[str, float] | None = None,
        clean: bool = True,
    ) -> str:
        """Stream plain-text prose. ``on_delta(text_so_far)`` is called as tokens arrive.

        ``sampling``: more samplers (``top_p``, the penalties) sent beside the temperature, under what the config's
        ``extra`` sets. ``clean`` False: the text is only stripped (no speaker label taken off, no cut sentence
        trimmed), as a chat client keeps a reply."""
        if (routed := self.routes.get(stage)) is not None:
            return await routed.prose(
                stage=stage,
                label=label,
                messages=messages,
                trace=trace,
                on_delta=on_delta,
                temperature=temperature,
                max_tokens=max_tokens,
                stop=stop,
                retries=retries,
                session=session,
                sampling=sampling,
                clean=clean,
            )
        cfg = self.config
        stops = list(dict.fromkeys([*cfg.stop, *stop]))[:4]  # OpenAI-style APIs accept at most 4
        params = self.params(
            stage,
            cfg.temperature if cfg.temperature is not None else temperature,
            max_tokens,
            session=session,
        )
        if sampling:
            params: dict[str, Any] = {**sampling, **params}
        last_error = ""
        for attempt in range(1, retries + 2):
            call = LLMCall(
                stage=stage,
                label=label,
                attempt=attempt,
                model=cfg.model,
                host=self.host,
                role=cfg.role,
                mode="prose",
                messages=list(messages),
                params=params,
                thinking=self.thinking_for(stage).label,
                pending=True,
            )
            trace.append(call)
            started = time.perf_counter()
            text, finish = "", None
            thought: list[str] = []  # the reasoning streamed apart from the text
            try:
                stream = await self._send(
                    call,
                    model=cfg.model,
                    # Callers build plain role/content dicts, which is exactly the OpenAI message shape.
                    messages=cast("list[ChatCompletionMessageParam]", messages),
                    stop=stops or None,
                    stream=True,
                    stream_options={"include_usage": True},
                    extra_headers=self._headers(session),
                    **params,
                )
                async for chunk in stream:
                    self._note_served(call, chunk)
                    if chunk.usage:
                        _record_usage(call, chunk.usage)
                    if not chunk.choices:
                        continue
                    if piece := _reasoning_text(chunk.choices[0].delta):
                        thought.append(piece)
                    delta = chunk.choices[0].delta.content or ""
                    if delta:
                        if call.first_token_s is None:
                            call.first_token_s = self._elapsed(call, started, first_token=True)
                        text += delta
                        if on_delta:
                            on_delta(text)
                    finish = chunk.choices[0].finish_reason or finish
            except asyncio.CancelledError:
                call.error = "cancelled"
                self._finish(call, started)
                raise
            except Exception as exc:  # network / API errors: recorded on the call; retried unless the config is wrong
                self._finish(call, started)
                call.raw_response = text
                _note_reasoning(call, "".join(thought))
                call.error = _error_text(exc)
                last_error = call.error
                if isinstance(exc, S.ClosedError):  # TASK-084: the copy stops; nothing to retry
                    raise
                if isinstance(exc, _CONFIG_ERRORS):
                    raise self.config_error(exc) from exc
                continue
            self._finish(call, started)
            call.raw_response = text
            _note_reasoning(call, "".join(thought))
            self._check_cut(call, messages, params["max_tokens"])
            cleaned = clean_prose(text, truncated=finish == "length") if clean else text.strip()
            hidden = hidden_thinking(call.completion_tokens, text)
            if not cleaned:
                call.error = f"empty response ({hidden})" if hidden else "empty response"
                last_error = call.error
                continue
            if finish == "length":
                call.error = (
                    "truncated at max_tokens"
                    + (" (trimmed to last full sentence)" if clean else "")
                    + (f"; {hidden}" if hidden else "")
                )
            call.ok = True
            self._check_thinking(call, stage, text)
            if on_delta:
                on_delta(cleaned)
            return cleaned
        raise LLMError(f"{label}: failed after {retries + 1} attempts: {last_error}")

    async def structured[T: BaseModel](
        self,
        *,
        stage: str,
        label: str,
        system: str,
        user: str,
        output: type[T],
        trace: list[LLMCall],
        temperature: float = 0.4,
        retries: int = 2,
        require: tuple[str, ...] = (),
        check: Callable[[T], Sequence[str] | Awaitable[Sequence[str]]] | None = None,
        session: str | None = None,
    ) -> T:
        """Call the model and parse its JSON into ``output``.

        ``require`` lists dotted field paths that must be non-empty for the answer to count.
        ``check`` lists rule breaks in a valid answer (soft): the answer is shown back once with them to fix (twice
        when the fix breaks a rule the answer before it kept), and the answer with the fewest breaks is returned if
        no fix comes back clean (the earliest on a tie). It may be a coroutine function (TASK-088: a model's reading of
        the answer).
        """
        if (routed := self.routes.get(stage)) is not None:
            return await routed.structured(
                stage=stage,
                label=label,
                system=system,
                user=user,
                output=output,
                trace=trace,
                temperature=temperature,
                retries=retries,
                require=require,
                check=check,
                session=session,
            )
        system = (
            f"{system}\n\nRespond with a single JSON object only, matching this structure "
            f"(comments describe the fields; do not include comments in your output):\n{schema_hint(output)}"
        )
        # The final, separate user message matters: with DeepSeek Flash (a reasoning model, via OpenRouter) a lone
        # user turn produced blank-key JSON on almost every adjudicator call, while the same request with this short
        # extra turn succeeded every time. Appending the same words to the user message did not help.
        base: list[ChatCompletionMessageParam] = [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ]
        messages: list[ChatCompletionMessageParam] = [
            *base,
            {"role": "user", "content": JSON_NUDGE},
        ]
        params = self.params(stage, temperature, self.structured_max_tokens(), session=session)
        schema = self.config.response_format == "json_schema"
        response_format = (
            {
                "type": "json_schema",
                "json_schema": {"name": stage, "schema": json_schema(output, require)},
            }
            if schema
            else {"type": "json_object"}
        )
        last_error = ""
        checked: list[tuple[T, LLMCall, list[str]]] = []  # valid answers and the rules each broke
        for attempt in range(1, retries + 2):
            call = LLMCall(
                stage=stage,
                label=label,
                attempt=attempt,
                model=self.config.model,
                host=self.host,
                role=self.config.role,
                mode="schema" if schema else "json",
                messages=list(messages),
                params=params,
                thinking=self.thinking_for(stage).label,
                pending=True,
            )
            trace.append(call)
            started = time.perf_counter()
            try:
                response = await self._send(
                    call,
                    model=self.config.model,
                    messages=messages,
                    response_format=response_format,
                    extra_headers=self._headers(session),
                    **params,
                )
            except asyncio.CancelledError:
                call.error = "cancelled"
                self._finish(call, started)
                raise
            except Exception as exc:  # network / API errors: recorded on the call; retried unless the config is wrong
                self._finish(call, started)
                call.error = _error_text(exc)
                last_error = call.error
                if isinstance(exc, S.ClosedError):  # TASK-084: the copy stops; nothing to retry
                    raise
                if isinstance(exc, _CONFIG_ERRORS):
                    raise self.config_error(exc) from exc
                continue
            self._finish(call, started)
            self._note_served(call, response)
            choice = response.choices[0]
            content = choice.message.content or ""
            call.raw_response = content
            _record_usage(call, response.usage)
            _note_reasoning(call, _reasoning_text(choice.message))
            self._check_thinking(call, stage, content)
            self._check_cut(call, messages, params["max_tokens"])
            if choice.finish_reason == "length":
                call.error = f"output truncated at max_tokens={params['max_tokens']}"
                last_error = call.error
                messages = [
                    *base,
                    {
                        "role": "user",
                        "content": "Your previous answer was too long and got cut off. Return the same JSON structure, but noticeably more concise.",
                    },
                ]
                continue
            if not content.strip():
                call.error = "empty response"
                last_error = call.error
                continue
            try:
                result = output.model_validate_json(_extract_json(content))
            except ValidationError as exc:
                call.error = str(exc)[:2000]
                last_error = call.error
                messages = [
                    *base,
                    {"role": "assistant", "content": content},
                    {
                        "role": "user",
                        "content": f"That output failed validation:\n{call.error}\nReturn the corrected, complete JSON object only.",
                    },
                ]
                continue
            empty = [path for path in require if not _lookup(result, path)]
            if empty:
                # Usually degenerate output (wrong/blank keys); don't feed it back, just re-ask.
                call.error = f"required fields empty: {', '.join(empty)}"
                last_error = call.error
                messages = [
                    *base,
                    {
                        "role": "user",
                        "content": "Your answer used wrong or empty keys. " + JSON_NUDGE,
                    },
                ]
                continue
            found = check(result) if check else []
            problems = list(await found if inspect.isawaitable(found) else found)
            checked.append((result, call, problems))
            if not problems:
                call.ok = True
                return result
            # One fix; a second only when the fix broke a rule the answer before it kept, with both sets of rules
            # named (devel/docs/experiments/0.4.x-phase0-final-run.md: a finale pacing fix moved the player
            # across the map, a rule the first answer had kept, and the fix was kept unchecked).
            earlier = {_rule(p) for _, _, ps in checked[:-1] for p in ps}
            new_break = any(_rule(p) not in earlier for p in problems)
            second = len(checked) == CHECK_FIXES
            if attempt <= retries and (len(checked) == 1 or (second and new_break)):
                call.error = "check: " + "; ".join(problems)
                last_error = call.error
                text = "That answer breaks these rules:\n" + "\n".join(f"- {p}" for p in problems)
                if second:
                    text += (
                        "\nThe answer before it broke these, which the corrected answer must not break either:\n"
                        + "\n".join(f"- {p}" for p in checked[0][2])
                    )
                messages = [
                    *base,
                    {"role": "assistant", "content": content},
                    {
                        "role": "user",
                        "content": text + "\nReturn the corrected, complete JSON object only.",
                    },
                ]
                continue
            return _best(checked)
        if checked:  # the fix attempts failed outright: the checked answers are still usable
            return _best(checked)
        raise LLMError(f"{label}: failed after {retries + 1} attempts: {last_error}")
