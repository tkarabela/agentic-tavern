"""LLMClient error handling and the online check, against a stubbed OpenAI client (no network)."""

import asyncio
from types import SimpleNamespace
from typing import TYPE_CHECKING

import httpx2 as httpx  # the HTTP client the openai SDK is built on
import openai
import pytest
from pydantic import BaseModel

from agentic_tavern.config import LLMConfig
from agentic_tavern.llm import LLMClient, LLMConfigError, LLMError, Models

if TYPE_CHECKING:
    from agentic_tavern.models import LLMCall


class Answer(BaseModel):
    text: str = ""


def _status_error(cls: type[openai.APIStatusError], code: int) -> openai.APIStatusError:
    request = httpx.Request("POST", "http://llm.test/v1/chat/completions")
    return cls("refused", response=httpx.Response(code, request=request), body=None)


def client_raising(exc: Exception, *, role: str = "planner") -> tuple[LLMClient, list[int]]:
    """An LLMClient whose every request raises ``exc``; the list counts the requests."""
    llm = LLMClient(
        LLMConfig(
            base_url="http://llm.test/v1", api_key="k", model="m", role=role, source="models.toml"
        )
    )
    calls: list[int] = []

    async def create(**_kw: object) -> None:
        calls.append(1)
        raise exc

    async def list_models() -> None:
        calls.append(1)
        raise exc

    stub = SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=create)),
        with_options=lambda **_kw: SimpleNamespace(models=SimpleNamespace(list=list_models)),
    )
    llm._client = stub  # type: ignore[assignment]  # a stub in place of AsyncOpenAI
    return llm, calls


@pytest.mark.parametrize(
    ("cls", "code", "problem"),
    [
        (openai.AuthenticationError, 401, "authentication failed"),
        (openai.PermissionDeniedError, 403, "access denied"),
        (openai.NotFoundError, 404, "model or URL not found"),
    ],
)
def test_configuration_errors_are_not_retried(cls, code, problem):
    llm, calls = client_raising(_status_error(cls, code))
    trace: list[LLMCall] = []
    with pytest.raises(LLMConfigError) as err:
        asyncio.run(
            llm.structured(stage="s", label="l", system="", user="", output=Answer, trace=trace)
        )
    assert len(calls) == 1 and len(trace) == 1 and not trace[0].ok
    message = str(err.value)
    assert problem in message and "models.toml" in message and "http://llm.test/v1" in message
    with pytest.raises(LLMConfigError):
        asyncio.run(llm.prose(stage="s", label="l", messages=[], trace=[]))
    assert len(calls) == 2


def test_other_errors_are_still_retried():
    llm, calls = client_raising(_status_error(openai.InternalServerError, 500))
    with pytest.raises(LLMError) as err:
        asyncio.run(
            llm.structured(stage="s", label="l", system="", user="", output=Answer, trace=[])
        )
    assert len(calls) == 3 and not isinstance(err.value, LLMConfigError)


def test_online_check_classifies_failures():
    request = httpx.Request("GET", "http://llm.test/v1/models")
    cases = {
        "auth_error": _status_error(openai.AuthenticationError, 401),
        "unreachable": openai.APIConnectionError(request=request),
        "error": _status_error(openai.InternalServerError, 500),
    }
    for expected, exc in cases.items():
        llm, _ = client_raising(exc)
        assert asyncio.run(llm.check_status())["status"] == expected


def test_online_check_reports_ok_and_is_cached():
    llm, _ = client_raising(RuntimeError("unused"))
    checks: list[int] = []

    async def list_models() -> SimpleNamespace:
        checks.append(1)
        return SimpleNamespace(data=[SimpleNamespace(id="other")])

    llm._client = SimpleNamespace(  # type: ignore[assignment]
        with_options=lambda **_kw: SimpleNamespace(models=SimpleNamespace(list=list_models))
    )
    models = Models(llm)
    status = asyncio.run(models.status())
    assert status["planner"]["status"] == "ok" and "not '" in (status["planner"]["message"])
    assert status["writer"] == status["planner"] and checks == [1]  # same endpoint: checked once
    asyncio.run(models.status())
    assert checks == [1]  # cached
    asyncio.run(models.status(refresh=True))
    assert checks == [1, 1]
