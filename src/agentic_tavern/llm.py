"""Structured-output LLM calls against an OpenAI-compatible endpoint (LiteLLM)."""

import json
import re
import time
import types
import typing
from typing import Literal, get_args, get_origin

from openai import AsyncOpenAI
from pydantic import BaseModel, ValidationError

from .config import LLMConfig
from .models import LLMCall

MAX_TOKENS = 16000
TIMEOUT_S = 240


def schema_hint(model: type[BaseModel], indent: int = 0) -> str:
    """Render a pydantic model as a commented JSON skeleton the LLM can fill in."""
    pad = "  " * (indent + 1)
    lines = ["{"]
    items = list(model.model_fields.items())
    for i, (name, field) in enumerate(items):
        value = _type_hint(field.annotation, indent + 1)
        comma = "," if i < len(items) - 1 else ""
        comment = f"  // {field.description}" if field.description else ""
        lines.append(f'{pad}"{name}": {value}{comma}{comment}')
    lines.append("  " * indent + "}")
    return "\n".join(lines)


def _type_hint(annotation, indent: int) -> str:
    origin = get_origin(annotation)
    if origin is Literal:
        return " | ".join(json.dumps(a) for a in get_args(annotation))
    if origin in (list, typing.List):
        (inner,) = get_args(annotation)
        return f"[{_type_hint(inner, indent)}, ...]"
    if origin in (typing.Union, types.UnionType):
        args = [a for a in get_args(annotation) if a is not type(None)]
        return _type_hint(args[0], indent)
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return schema_hint(annotation, indent)
    return {str: '"string"', int: "integer", float: "number", bool: "boolean"}.get(annotation, '"string"')


_FENCE = re.compile(r"^\s*```(?:json)?\s*|\s*```\s*$", re.IGNORECASE)


def _extract_json(text: str) -> str:
    text = _FENCE.sub("", text.strip())
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end > start:
        return text[start : end + 1]
    return text


def _lookup(model: BaseModel, path: str):
    value = model
    for part in path.split("."):
        value = getattr(value, part, None)
    return value


class LLMError(RuntimeError):
    pass


class LLMClient:
    def __init__(self, config: LLMConfig):
        self.config = config
        self._client = AsyncOpenAI(api_key=config.api_key, base_url=config.base_url, timeout=TIMEOUT_S)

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
    ) -> T:
        """Call the model and parse its JSON into ``output``.

        ``require`` lists dotted field paths that must be non-empty for the answer to count.
        """
        system = (
            f"{system}\n\nRespond with a single JSON object only, matching this structure "
            f"(comments describe the fields; do not include comments in your output):\n{schema_hint(output)}"
        )
        messages: list[dict] = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        last_error = ""
        for attempt in range(1, retries + 2):
            call = LLMCall(stage=stage, label=label, attempt=attempt, model=self.config.model, messages=list(messages))
            trace.append(call)
            started = time.perf_counter()
            try:
                response = await self._client.chat.completions.create(
                    model=self.config.model,
                    messages=messages,
                    temperature=temperature,
                    max_tokens=MAX_TOKENS,
                    response_format={"type": "json_object"},
                )
            except Exception as exc:  # network / API errors: record and retry
                call.latency_s = round(time.perf_counter() - started, 2)
                call.error = f"{type(exc).__name__}: {exc}"
                last_error = call.error
                continue
            call.latency_s = round(time.perf_counter() - started, 2)
            choice = response.choices[0]
            content = choice.message.content or ""
            call.raw_response = content
            if response.usage:
                call.prompt_tokens = response.usage.prompt_tokens
                call.completion_tokens = response.usage.completion_tokens
            if choice.finish_reason == "length":
                call.error = f"output truncated at max_tokens={MAX_TOKENS}"
                last_error = call.error
                messages = messages[:2] + [
                    {"role": "user", "content": "Your previous answer was too long and got cut off. Return the same JSON structure, but noticeably more concise."}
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
                messages = messages[:2] + [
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
                messages = messages[:2] + [
                    {"role": "user", "content": "Use exactly the field names from the structure above and fill every field."}
                ]
                continue
            call.ok = True
            return result
        raise LLMError(f"{label}: failed after {retries + 1} attempts: {last_error}")
