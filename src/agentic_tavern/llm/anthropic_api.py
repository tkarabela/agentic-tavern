"""TASK-103: the engine's requests sent to Anthropic's Messages API (``provider = "anthropic"``).

The engine builds every request in the OpenAI chat-completions shape, and traces, replays and calls made ahead
(TASK-084) all work on that shape. ``AnthropicTransport`` sits where a request leaves the process
(``LLMClient._create``): it rewrites the request for ``messages.create`` and gives the answer back as an OpenAI
``ChatCompletion`` (or a stream of ``ChatCompletionChunk``), so the rest of the client reads it as it reads any other.

What the rewrite does:

- system messages go to the top-level ``system``; the other messages keep their order, with turns of the same role
  next to each other joined (the engine sends the JSON nudge as a second user message);
- ``response_format`` json_schema becomes ``output_config.format``; json_object needs nothing (the prompt asks for
  one JSON object and the client takes it out of the text);
- ``temperature`` and ``top_p`` are dropped (API version 2026-10-21 has no sampling parameters), and so is
  ``prompt_cache_key``; the request is cached with a top-level ``cache_control`` instead;
- ``stop`` becomes ``stop_sequences``; ``extra_body`` (``extra`` and ``thinking``'s fields) is merged into the
  request as Anthropic's own fields;
- the answer's text blocks are the content and its thinking blocks the reasoning (empty unless ``thinking.display``
  is set: Claude's thinking is "omitted" by default); ``max_tokens`` is the finish reason "length", a refusal an
  error naming its category; a cache read counts in the prompt tokens and as ``cached_tokens``.

API errors are raised as the OpenAI SDK's classes for the same status, so the client's handling of a wrong key or
model applies unchanged.
"""

from typing import TYPE_CHECKING, Any

import anthropic
import openai
from openai.types import CompletionUsage
from openai.types.chat import ChatCompletion, ChatCompletionChunk
from openai.types.chat.chat_completion import Choice
from openai.types.chat.chat_completion_chunk import Choice as ChunkChoice
from openai.types.chat.chat_completion_chunk import ChoiceDelta
from openai.types.chat.chat_completion_message import ChatCompletionMessage
from openai.types.completion_usage import PromptTokensDetails

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Mapping, Sequence

# What the OpenAI request has that the Messages API does not take (or the transport sets itself)
_DROPPED = ("temperature", "top_p", "prompt_cache_key", "stream_options")
SERVER_ERROR = 500
_FINISH = {"end_turn": "stop", "stop_sequence": "stop", "max_tokens": "length"}
_OPENAI_ERRORS: dict[int, type[openai.APIStatusError]] = {
    400: openai.BadRequestError,
    401: openai.AuthenticationError,
    403: openai.PermissionDeniedError,
    404: openai.NotFoundError,
    409: openai.ConflictError,
    422: openai.UnprocessableEntityError,
    429: openai.RateLimitError,
}


class RefusalError(RuntimeError):
    """The model declined the request (``stop_reason: "refusal"``)."""


def _text(content: object) -> str:
    """A message's content as text (a string, or a list of text parts)."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(str(p.get("text", "")) for p in content if isinstance(p, dict))
    return str(content or "")


def _merge(base: dict, override: Mapping[str, object]) -> dict:
    out = dict(base)
    for k, v in override.items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def messages_request(request: Mapping[str, Any]) -> dict[str, Any]:
    """The ``messages.create`` arguments for an OpenAI-shaped ``request`` (see the module doc)."""
    system: list[str] = []
    turns: list[dict[str, Any]] = []
    for message in request["messages"]:
        role, text = message["role"], _text(message.get("content"))
        if role in ("system", "developer"):
            system.append(text)
        elif turns and turns[-1]["role"] == role:
            turns[-1]["content"].append({"type": "text", "text": text})
        else:
            turns.append({"role": role, "content": [{"type": "text", "text": text}]})
    if turns and turns[-1]["role"] == "assistant":
        msg = "Claude takes no assistant prefill: the request must end with a user message"
        raise ValueError(msg)
    body: dict[str, Any] = {"cache_control": {"type": "ephemeral"}}
    if system:
        body["system"] = "\n\n".join(system)
    if stops := [s for s in request.get("stop") or () if s.strip()]:
        body["stop_sequences"] = stops
    response_format = request.get("response_format") or {}
    if response_format.get("type") == "json_schema":
        schema = response_format["json_schema"]["schema"]
        body["output_config"] = {"format": {"type": "json_schema", "schema": schema}}
    extra = {k: v for k, v in (request.get("extra_body") or {}).items() if k not in _DROPPED}
    body = _merge(body, extra)
    return {
        "model": request["model"],
        "max_tokens": request["max_tokens"],
        "messages": turns,
        "extra_body": body,  # passed through as JSON, so a field this SDK version does not type still goes out
        "extra_headers": request.get("extra_headers") or None,
    }


def openai_error(exc: anthropic.APIError) -> Exception:
    """The OpenAI SDK's error for ``exc`` (same status, response and body), so the client handles it as its own."""
    if isinstance(exc, anthropic.APIStatusError):
        cls = _OPENAI_ERRORS.get(exc.status_code)
        if cls is None:
            cls = (
                openai.InternalServerError
                if exc.status_code >= SERVER_ERROR
                else openai.APIStatusError
            )
        return cls(exc.message, response=exc.response, body=exc.body)
    if isinstance(exc, anthropic.APITimeoutError):
        return openai.APITimeoutError(request=exc.request)
    if isinstance(exc, anthropic.APIConnectionError):
        return openai.APIConnectionError(message=exc.message, request=exc.request)
    return exc


def _refusal(details: object) -> RefusalError:
    category = getattr(details, "category", None)
    explanation = getattr(details, "explanation", None)
    return RefusalError(
        "refused by the model"
        + (f" ({category})" if category else "")
        + (f": {explanation}" if explanation else "")
    )


def _usage(usage: object, output_tokens: int | None = None) -> CompletionUsage:
    read = getattr(usage, "cache_read_input_tokens", None) or 0
    written = getattr(usage, "cache_creation_input_tokens", None) or 0
    prompt = (getattr(usage, "input_tokens", None) or 0) + read + written
    completion = (
        output_tokens if output_tokens is not None else getattr(usage, "output_tokens", 0) or 0
    )
    return CompletionUsage(
        prompt_tokens=prompt,
        completion_tokens=completion,
        total_tokens=prompt + completion,
        prompt_tokens_details=PromptTokensDetails(cached_tokens=read),
    )


def completion(message: anthropic.types.Message) -> ChatCompletion:
    """A Messages answer as an OpenAI completion."""
    if message.stop_reason == "refusal":
        raise _refusal(getattr(message, "stop_details", None))
    text = "".join(b.text for b in message.content if b.type == "text")
    thought = "".join(
        getattr(b, "thinking", "") or "" for b in message.content if b.type == "thinking"
    )
    return ChatCompletion(
        id=message.id,
        object="chat.completion",
        created=0,
        model=message.model,
        choices=[
            Choice(
                index=0,
                finish_reason=_FINISH.get(message.stop_reason or "", "stop"),  # pyrefly: ignore[bad-argument-type] - one of the literals
                message=ChatCompletionMessage(
                    role="assistant",
                    content=text,
                    **({"reasoning_content": thought} if thought else {}),
                ),
            )
        ],
        usage=_usage(message.usage),
    )


class AnthropicTransport:
    """One model's connection to the Messages API."""

    def __init__(
        self, *, api_key: str, base_url: str, timeout: float, headers: dict[str, str]
    ) -> None:
        self.client = anthropic.AsyncAnthropic(
            api_key=api_key, base_url=base_url, timeout=timeout, default_headers=headers
        )

    async def create(self, **request: Any) -> Any:  # noqa: ANN401 - a ChatCompletion, or an async iterator of chunks
        body = messages_request(request)
        try:
            if request.get("stream"):
                events = await self.client.messages.create(**body, stream=True)
                return _chunks(events, request["model"])
            message = await self.client.messages.create(**body)
        except anthropic.APIError as exc:
            raise openai_error(exc) from exc
        return completion(message)

    async def model_ids(self) -> list[str]:
        """The models the key can use (the online check)."""
        try:
            page = await self.client.with_options(max_retries=0).models.list()
        except anthropic.APIError as exc:
            raise openai_error(exc) from exc
        return [m.id for m in page.data]


def _chunk(
    model: str, choices: Sequence[ChunkChoice], usage: CompletionUsage | None = None
) -> ChatCompletionChunk:
    return ChatCompletionChunk(
        id="anthropic",
        object="chat.completion.chunk",
        created=0,
        model=model,
        choices=list(choices),
        usage=usage,
    )


async def _chunks(events: AsyncIterator[Any], model: str) -> AsyncIterator[ChatCompletionChunk]:
    """A Messages event stream as OpenAI chunks: text and thinking as they come, then the finish and the usage."""
    start_usage: object = None
    output_tokens: int | None = None
    stop_reason, stop_details = None, None
    try:
        async for event in events:
            if event.type == "message_start":
                start_usage, model = event.message.usage, event.message.model or model
            elif event.type == "content_block_delta":
                delta = event.delta
                if delta.type == "text_delta" and delta.text:
                    yield _chunk(
                        model, [ChunkChoice(index=0, delta=ChoiceDelta(content=delta.text))]
                    )
                elif delta.type == "thinking_delta" and delta.thinking:
                    yield _chunk(
                        model,
                        [ChunkChoice(index=0, delta=ChoiceDelta(reasoning_content=delta.thinking))],
                    )  # pyrefly: ignore[unexpected-keyword] - kept as an extra field
            elif event.type == "message_delta":
                stop_reason = event.delta.stop_reason or stop_reason
                stop_details = getattr(event.delta, "stop_details", None) or stop_details
                output_tokens = getattr(event.usage, "output_tokens", None) or output_tokens
    except anthropic.APIError as exc:
        raise openai_error(exc) from exc
    if stop_reason == "refusal":
        raise _refusal(stop_details)
    finish = _FINISH.get(stop_reason or "", "stop")
    yield _chunk(model, [ChunkChoice(index=0, delta=ChoiceDelta(), finish_reason=finish)])  # pyrefly: ignore[bad-argument-type] - one of the literals
    if start_usage is not None:
        yield _chunk(model, [], _usage(start_usage, output_tokens))
