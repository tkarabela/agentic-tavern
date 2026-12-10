"""LLMClient error handling and the online check, against a stubbed OpenAI client (no network)."""

import asyncio
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import httpx2 as httpx  # the HTTP client the openai SDK is built on
import openai
import pytest
from pydantic import BaseModel

from agentic_tavern.game.enums import Pressure, ProseLength
from agentic_tavern.llm.client import LLMClient, LLMConfigError, LLMError, schema_hint
from agentic_tavern.llm.models import Models
from agentic_tavern.settings import LLMConfig

if TYPE_CHECKING:
    from agentic_tavern.llm.trace import LLMCall


class Answer(BaseModel):
    text: str = ""


def _status_error(cls: type[openai.APIStatusError], code: int) -> openai.APIStatusError:
    request = httpx.Request("POST", "http://llm.test/v1/chat/completions")
    return cls("refused", response=httpx.Response(code, request=request), body=None)


def client_raising(exc: Exception, *, role: str = "planner") -> tuple[LLMClient, list[int]]:
    """An LLMClient whose every request raises ``exc``; the list counts the requests."""
    llm = LLMClient(
        LLMConfig(
            base_url="http://llm.test/v1", api_key="k", model="m", role=role, source="tavern.toml"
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
    assert problem in message and "tavern.toml" in message and "http://llm.test/v1" in message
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


# --- structured(): what each kind of bad answer makes it ask next ---


class Reply(BaseModel):
    text: str = ""
    count: int = 0


def client_answering(*answers: tuple[str, str]) -> tuple[LLMClient, list[list[dict]]]:
    """An LLMClient whose requests get ``answers`` in order, as (content, finish_reason); the list holds the messages
    of each request."""
    llm, _ = client_raising(RuntimeError("unused"))
    queue = list(answers)
    sent: list[list[dict]] = []

    async def create(*, messages: list[dict], **_kw: object) -> SimpleNamespace:
        sent.append(messages)
        content, finish = queue.pop(0)
        message = SimpleNamespace(content=content)
        return SimpleNamespace(
            choices=[SimpleNamespace(message=message, finish_reason=finish)], usage=None
        )

    llm._client = SimpleNamespace(  # type: ignore[assignment]  # a stub in place of AsyncOpenAI
        chat=SimpleNamespace(completions=SimpleNamespace(create=create))
    )
    return llm, sent


def ask(llm: LLMClient, trace: list[LLMCall], require: tuple[str, ...] = ()) -> Reply:
    return asyncio.run(
        llm.structured(
            stage="s",
            label="l",
            system="SYS",
            user="USER",
            output=Reply,
            trace=trace,
            require=require,
        )
    )


def test_a_fenced_answer_with_chatter_is_parsed():
    llm, sent = client_answering(('Sure!\n```json\n{"text": "hi", "count": 2}\n```', "stop"))
    trace: list[LLMCall] = []
    assert ask(llm, trace) == Reply(text="hi", count=2)
    assert len(sent) == 1 and trace[0].ok
    system, user, nudge = sent[0]
    assert system["role"] == "system" and '"text": "string"' in system["content"]
    assert user["content"] == "USER" and nudge["content"].startswith("Use exactly the field names")


def test_an_invalid_answer_is_shown_back_with_the_error():
    llm, sent = client_answering(('{"count": "many"}', "stop"), ('{"count": 3}', "stop"))
    trace: list[LLMCall] = []
    assert ask(llm, trace).count == 3
    assert not trace[0].ok and "count" in trace[0].error and trace[1].ok
    repair = sent[1]
    assert repair[2] == {"role": "assistant", "content": '{"count": "many"}'}
    assert repair[3]["content"].startswith("That output failed validation")


def test_a_truncated_answer_asks_for_a_shorter_one():
    llm, sent = client_answering(('{"text": "a very lo', "length"), ('{"text": "short"}', "stop"))
    trace: list[LLMCall] = []
    assert ask(llm, trace).text == "short"
    assert "truncated" in trace[0].error
    assert (
        len(sent[1]) == 3 and "too long" in sent[1][2]["content"]
    )  # the cut answer is not fed back


def test_empty_required_fields_are_asked_again_without_the_answer():
    llm, sent = client_answering(('{"txt": "hi"}', "stop"), ('{"text": "hi"}', "stop"))
    trace: list[LLMCall] = []
    assert ask(llm, trace, require=("text",)).text == "hi"
    assert trace[0].error == "required fields empty: text"
    assert len(sent[1]) == 3 and "wrong or empty keys" in sent[1][2]["content"]


def test_empty_answers_are_retried_until_the_attempts_run_out():
    llm, sent = client_answering(("", "stop"), ("  ", "stop"), ("", "stop"))
    trace: list[LLMCall] = []
    with pytest.raises(LLMError, match="failed after 3 attempts: empty response"):
        ask(llm, trace)
    assert len(sent) == 3 and [c.attempt for c in trace] == [1, 2, 3]
    assert sent[1] == sent[0]  # nothing to repair: the same request again


def test_the_planner_sees_an_enum_as_its_values():
    class Pick(BaseModel):
        length: ProseLength = ProseLength.MEDIUM
        pressure: Pressure | None = None

    hint = schema_hint(Pick)
    assert '"length": "short" | "medium" | "long"' in hint
    assert '"pressure": "low" | "medium" | "high"' in hint
    assert Pick.model_validate_json('{"length": "long"}').length == ProseLength.LONG == "long"


# --- structured(check=…): rule breaks in a valid answer are shown back once ---


def ask_checked(llm: LLMClient, trace: list[LLMCall]) -> Reply:
    return asyncio.run(
        llm.structured(
            stage="s",
            label="l",
            system="SYS",
            user="USER",
            output=Reply,
            trace=trace,
            check=lambda r: [] if r.count > 0 else ["count must be positive"],
        )
    )


def test_a_rule_break_is_shown_back_once_to_fix():
    llm, sent = client_answering(('{"count": 0}', "stop"), ('{"count": 2}', "stop"))
    trace: list[LLMCall] = []
    assert ask_checked(llm, trace).count == 2
    assert trace[0].error == "check: count must be positive" and not trace[0].ok and trace[1].ok
    assert sent[1][2] == {"role": "assistant", "content": '{"count": 0}'}
    assert "breaks these rules:\n- count must be positive" in sent[1][3]["content"]


def test_an_unfixed_rule_break_keeps_the_first_answer_after_one_try():
    llm, sent = client_answering(
        ('{"count": 0, "text": "a"}', "stop"), ('{"count": -1, "text": "b"}', "stop")
    )
    trace: list[LLMCall] = []
    assert ask_checked(llm, trace) == Reply(text="a", count=0)  # the fix did no better
    assert len(sent) == 2 and trace[0].ok and not trace[1].ok
    assert trace[0].error.startswith("check (kept)")


def _two_rules(r: Reply) -> list[str]:
    return [
        p
        for p, broken in (
            ("count must be positive", r.count <= 0),
            ("text must be set", not r.text),
        )
        if broken
    ]


def test_a_fix_that_breaks_another_rule_is_checked_and_fixed_again():
    llm, sent = client_answering(
        ('{"count": 0, "text": "a"}', "stop"),
        ('{"count": 1}', "stop"),  # fixes the count, drops the text
        ('{"count": 1, "text": "c"}', "stop"),
    )
    trace: list[LLMCall] = []
    res = asyncio.run(
        llm.structured(
            stage="s", label="l", system="S", user="U", output=Reply, trace=trace, check=_two_rules
        )
    )
    assert res == Reply(text="c", count=1) and len(sent) == 3
    third = sent[2][3]["content"]
    assert (
        "- text must be set" in third
        and "must not break either:\n- count must be positive" in third
    )


def test_a_fix_that_trades_one_break_for_another_keeps_the_first_answer():
    llm, sent = client_answering(
        ('{"count": 0, "text": "a"}', "stop"),
        ('{"count": 1}', "stop"),
        ('{"count": 1}', "stop"),
    )
    trace: list[LLMCall] = []
    res = asyncio.run(
        llm.structured(
            stage="s", label="l", system="S", user="U", output=Reply, trace=trace, check=_two_rules
        )
    )
    assert res == Reply(text="a", count=0) and len(sent) == 3 and trace[0].ok


def test_a_failed_fix_falls_back_to_the_checked_answer():
    llm, _ = client_answering(('{"count": 0, "text": "a"}', "stop"), ("", "stop"), ("", "stop"))
    trace: list[LLMCall] = []
    assert ask_checked(llm, trace) == Reply(text="a", count=0)
    assert trace[0].ok and trace[0].error.startswith("check (kept)")


# --- [planner] response_format = "json_schema" ---


def _formats_sent(response_format: str, require: tuple[str, ...]) -> tuple[dict, LLMCall]:
    """What a structured() call sends as ``response_format`` under the given setting, and its trace record."""
    from dataclasses import replace

    llm, _ = client_answering(('{"text": "hi"}', "stop"))
    llm.config = replace(llm.config, response_format=response_format)
    create: Any = llm._client.chat.completions.create
    sent: list[dict] = []

    async def spy(**kw: object) -> object:
        sent.append(kw["response_format"])  # type: ignore[arg-type]
        return await create(**kw)

    llm._client.chat.completions.create = spy  # type: ignore[attr-defined]
    trace: list[LLMCall] = []
    assert ask(llm, trace, require=require).text == "hi"
    return sent[0], trace[0]


def test_json_schema_output_is_opt_in_and_keeps_optional_fields_optional():
    from agentic_tavern.game.llm_schemas import Adjudication, DirectorTurn
    from agentic_tavern.llm.client import json_schema

    sent, call = _formats_sent("json_object", ())
    assert sent == {"type": "json_object"} and call.mode == "json"
    sent, call = _formats_sent("json_schema", ("text",))
    assert sent["type"] == "json_schema" and call.mode == "schema"
    schema = sent["json_schema"]["schema"]
    assert schema["additionalProperties"] is False and schema["required"] == ["text"]
    assert schema["properties"]["text"]["minLength"] == 1  # "count" has a default: optional

    # the engine's real outputs: required paths reach into nested models
    sheet = json_schema(Adjudication, ("beat_sheet.closing_hook",))["$defs"]["BeatSheet"]
    assert (
        "closing_hook" in sheet["required"]
        and sheet["properties"]["closing_hook"]["minLength"] == 1
    )
    assert json_schema(DirectorTurn, ("candidates",))["properties"]["candidates"]["minItems"] == 1


def test_an_unknown_response_format_is_a_settings_error():
    import pytest

    from agentic_tavern.settings import SettingsError, _llm

    with pytest.raises(SettingsError, match="response_format"):
        _llm({"base_url": "http://x", "model": "m", "response_format": "xml"}, "planner")
    assert _llm({"base_url": "http://x", "model": "m"}, "planner").response_format == "json_object"  # type: ignore[union-attr]


# --- session affinity: a game's id reaches the gateway, its stage keys the prompt cache ---

SESSION = "20260101-120000"
SESSION_HEADERS = {"x-session-id": SESSION, "x-tavern-session-id": SESSION}


def client_recording(**config: Any) -> tuple[LLMClient, list[dict]]:
    """An LLMClient whose requests fail after being recorded: each attempt's kwargs end up in the list."""
    llm = LLMClient(LLMConfig(base_url="http://llm.test/v1", api_key="k", model="m", **config))
    sent: list[dict] = []

    async def create(**kw: object) -> None:
        sent.append(kw)
        raise RuntimeError("recorded")

    llm._client = SimpleNamespace(  # type: ignore[assignment]  # a stub in place of AsyncOpenAI
        chat=SimpleNamespace(completions=SimpleNamespace(create=create))
    )
    return llm, sent


def test_a_session_reaches_the_headers_and_the_stage_prompt_cache_key():
    llm, sent = client_recording()
    with pytest.raises(LLMError):
        asyncio.run(
            llm.prose(stage="writer", label="l", messages=[], trace=[], retries=0, session=SESSION)
        )
    with pytest.raises(LLMError):
        asyncio.run(
            llm.structured(
                stage="adjudicator",
                label="l",
                system="",
                user="",
                output=Answer,
                trace=[],
                retries=0,
                session=SESSION,
            )
        )
    assert [request["extra_headers"] for request in sent] == [SESSION_HEADERS, SESSION_HEADERS]
    assert [request["extra_body"] for request in sent] == [
        {"prompt_cache_key": f"{SESSION}-writer"},
        {"prompt_cache_key": f"{SESSION}-adjudicator"},
    ]


def test_session_ids_are_sent_as_a_gateway_accepts_them():
    """LiteLLM and opencode go take ``^[A-Za-z0-9_-]{8,}$`` and drop anything else."""
    import re

    from agentic_tavern.llm.client import session_headers, session_id

    accepted = re.compile(r"^[A-Za-z0-9_-]{8,}$")
    assert session_id(SESSION) == SESSION  # game and run ids pass unchanged
    for raw in ("game:1/x y", "abc", "20261117-011337-5"):
        assert all(accepted.match(v) for v in session_headers(raw).values())
    llm, _ = client_recording()
    key = llm.params("writer", 0.9, 700, session="g:1")["extra_body"]["prompt_cache_key"]
    assert accepted.match(key)


def test_without_a_session_no_session_headers_or_cache_key_are_sent():
    llm, sent = client_recording()
    with pytest.raises(LLMError):
        asyncio.run(llm.prose(stage="writer", label="l", messages=[], trace=[], retries=0))
    assert sent[0]["extra_headers"] == {} and "extra_body" not in sent[0]


def test_a_configured_prompt_cache_key_wins_over_the_generated_one():
    llm, _ = client_recording(extra={"prompt_cache_key": "one-shared-prefix"})
    params = llm.params("writer", 0.9, 700, session=SESSION)
    assert params["extra_body"] == {"prompt_cache_key": "one-shared-prefix"}


def test_every_llm_call_in_the_engine_passes_a_session():
    """Some gateways refuse a request without one (opencode go: MissingSessionID), so no call may leave it out."""
    import ast
    from pathlib import Path

    import agentic_tavern

    missing = [
        f"{path.name}:{node.lineno}"
        for path in Path(agentic_tavern.__file__).parent.rglob("*.py")
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr in {"structured", "prose"}
        and not {k.arg for k in node.keywords} & {"session", None}
    ]
    assert missing == []


# --- the answer caps and hidden thinking (TASK-049) ---


def client_streaming(*answers: tuple[str, str, int], **config: Any) -> tuple[LLMClient, list[dict]]:
    """An LLMClient whose prose requests stream ``answers`` in order, as (content, finish_reason, completion
    tokens); the list holds each request's kwargs."""
    llm = LLMClient(LLMConfig(base_url="http://llm.test/v1", api_key="k", model="m", **config))
    queue = list(answers)
    sent: list[dict] = []

    async def create(**kw: object) -> object:
        sent.append(kw)
        content, finish, tokens = queue.pop(0)

        async def stream() -> Any:
            usage = SimpleNamespace(prompt_tokens=100, completion_tokens=tokens)
            yield SimpleNamespace(
                usage=None,
                choices=[
                    SimpleNamespace(delta=SimpleNamespace(content=content), finish_reason=None)
                ],
            )
            yield SimpleNamespace(
                usage=None,
                choices=[SimpleNamespace(delta=SimpleNamespace(content=""), finish_reason=finish)],
            )
            yield SimpleNamespace(usage=usage, choices=[])

        return stream()

    llm._client = SimpleNamespace(  # type: ignore[assignment]  # a stub in place of AsyncOpenAI
        chat=SimpleNamespace(completions=SimpleNamespace(create=create))
    )
    return llm, sent


def test_an_empty_beat_whose_tokens_went_out_of_sight_says_so():
    llm, _ = client_streaming(("", "length", 600), ("", "length", 600))
    trace: list[LLMCall] = []
    with pytest.raises(LLMError) as err:
        asyncio.run(llm.prose(stage="writer", label="writer (turn)", messages=[], trace=trace))
    assert "600 tokens generated, none as text: the model may be thinking" in str(err.value)
    assert all("600 tokens generated" in c.error for c in trace) and len(trace) == 2


def test_a_cut_beat_names_hidden_thinking_and_a_plain_cut_does_not():
    prose = "She turned. " * 25  # 300 characters: about 75 tokens
    llm, _ = client_streaming((prose, "length", 600), (prose * 8, "length", 600))
    trace: list[LLMCall] = []
    asyncio.run(llm.prose(stage="writer", label="l", messages=[], trace=trace, retries=0))
    assert trace[0].ok and "; 600 tokens generated, about 75 as text" in trace[0].error
    trace = []
    asyncio.run(llm.prose(stage="writer", label="l", messages=[], trace=trace, retries=0))
    assert trace[0].error == "truncated at max_tokens (trimmed to last full sentence)"


def test_a_complete_beat_is_never_flagged():
    from agentic_tavern.llm.client import hidden_thinking

    beat = "x" * 1200  # about 300 tokens
    assert hidden_thinking(300, beat) == "" and hidden_thinking(None, "") == ""
    assert hidden_thinking(480, beat) == ""  # a language with more tokens per character
    assert hidden_thinking(350, "") == (
        "350 tokens generated, none as text: the model may be thinking (check the writer's thinking switch)"
    )
    assert hidden_thinking(150, "") == ""  # too few tokens to tell


def test_a_structured_answer_leaves_a_small_context_three_quarters_for_the_prompt():
    from agentic_tavern.llm.client import MAX_TOKENS, structured_max_tokens

    assert structured_max_tokens(None) == MAX_TOKENS == 16000
    assert structured_max_tokens(1_000_000) == structured_max_tokens(64_000) == 16000
    assert structured_max_tokens(32_768) == 8192 and structured_max_tokens(16_384) == 4096
    for context, cap in ((32_768, 8192), (1_000_000, 16000), (None, 16000)):
        llm, sent = client_recording(context=context)
        with pytest.raises(LLMError):
            asyncio.run(
                llm.structured(
                    stage="adjudicator",
                    label="l",
                    system="",
                    user="",
                    output=Answer,
                    trace=[],
                    retries=0,
                )
            )
        assert sent[0]["max_tokens"] == cap
    llm, sent = client_recording(context=32_768, roles={"adjudicator": {"max_tokens": 12000}})
    with pytest.raises(LLMError):
        asyncio.run(
            llm.structured(
                stage="adjudicator",
                label="l",
                system="",
                user="",
                output=Answer,
                trace=[],
                retries=0,
            )
        )
    assert sent[0]["max_tokens"] == 12000  # a per-role cap still wins


def _recording(sent: list[tuple[str, dict]], name: str) -> SimpleNamespace:
    """A stand-in for AsyncOpenAI that records each request under ``name`` and fails it."""

    async def create(**kw: object) -> None:
        sent.append((name, kw))
        raise RuntimeError("recorded")

    async def models_list() -> SimpleNamespace:
        if name == "cloud":
            raise RuntimeError("no route to host")
        return SimpleNamespace(data=[])

    return SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=create)),
        models=SimpleNamespace(list=models_list),
        with_options=lambda **_: _recording(sent, name),
    )


def _routed_planner() -> LLMClient:
    cloud = LLMConfig(
        base_url="https://cloud.test/v1",
        api_key="sk",
        model="big",
        alias="cloud",
        roles={"director": {"temperature": 0.7}, "adjudicator": {}},
    )
    return LLMClient(
        LLMConfig(
            base_url="http://localhost:8080/v1",
            api_key="none",
            model="local-model",
            alias="local",
            routes={"director": cloud, "adjudicator": cloud},
        )
    )


def test_a_routed_stage_is_served_by_its_model_and_its_trace_names_the_endpoint():
    llm = _routed_planner()
    cloud = llm.routes["director"]
    assert llm.routes["adjudicator"] is cloud and llm.routed() == [cloud]  # one client per alias
    assert llm.for_stage("interpreter") is llm and cloud.host == "cloud.test"
    sent: list[tuple[str, dict]] = []
    llm._client = _recording(sent, "local")  # type: ignore[assignment]
    cloud._client = _recording(sent, "cloud")  # type: ignore[assignment]
    trace: list[LLMCall] = []
    for stage in ("interpreter", "director", "adjudicator"):
        with pytest.raises(LLMError):
            asyncio.run(
                llm.structured(
                    stage=stage,
                    label="l",
                    system="",
                    user="",
                    output=Answer,
                    trace=trace,
                    retries=0,
                )
            )
    with pytest.raises(LLMError):
        asyncio.run(llm.prose(stage="director", label="l", messages=[], trace=trace, retries=0))
    assert [(name, kw["model"]) for name, kw in sent] == [
        ("local", "local-model"),
        ("cloud", "big"),
        ("cloud", "big"),
        ("cloud", "big"),
    ]
    assert sent[1][1]["temperature"] == 0.7  # the stage's override, on its own model
    assert [(c.stage, c.model, c.host) for c in trace] == [
        ("interpreter", "local-model", "localhost:8080"),
        ("director", "big", "cloud.test"),
        ("adjudicator", "big", "cloud.test"),
        ("director", "big", "cloud.test"),
    ]


def test_a_routed_model_that_is_down_is_the_role_s_status():
    llm = _routed_planner()
    sent: list[tuple[str, dict]] = []
    llm._client = _recording(sent, "local")  # type: ignore[assignment]
    llm.routes["director"]._client = _recording(sent, "cloud")  # type: ignore[assignment]
    status = asyncio.run(llm.check_status())
    assert status["status"] == "error"
    assert status["message"].startswith(
        "[models.cloud] (director, adjudicator): RuntimeError: no route"
    )


def test_a_check_may_be_a_coroutine_function():
    """TASK-088.3: the choice check is a model call, so ``check`` may be awaited."""

    async def check(r: Reply) -> list[str]:
        await asyncio.sleep(0)
        return [] if r.count > 0 else ["count must be positive"]

    llm, sent = client_answering(('{"count": 0}', "stop"), ('{"count": 3}', "stop"))
    trace: list[LLMCall] = []
    result = asyncio.run(
        llm.structured(
            stage="s", label="l", system="S", user="U", output=Reply, trace=trace, check=check
        )
    )
    assert result.count == 3 and trace[0].error == "check: count must be positive" and trace[1].ok
    assert "breaks these rules:\n- count must be positive" in sent[1][3]["content"]


# --- a call that is still running is not a failed one (TASK-027) ---


def _llm_with(create: Any) -> LLMClient:
    llm = LLMClient(
        LLMConfig(base_url="http://llm.test/v1", api_key="k", model="m", role="planner", source="t")
    )
    llm._client = SimpleNamespace(  # type: ignore[assignment]  # a stub in place of AsyncOpenAI
        chat=SimpleNamespace(completions=SimpleNamespace(create=create))
    )
    return llm


def _completion(content: str) -> SimpleNamespace:
    return SimpleNamespace(
        model="m",
        system_fingerprint=None,
        usage=None,
        choices=[SimpleNamespace(message=SimpleNamespace(content=content), finish_reason="stop")],
    )


def test_a_call_in_flight_is_marked_pending_until_it_ends():
    trace: list[LLMCall] = []
    seen: list[tuple[bool, bool]] = []

    async def create(**_kw: object) -> SimpleNamespace:
        seen.append((trace[0].pending, trace[0].ok))  # the request is out; the call is in the trace
        return _completion('{"text": "hi"}')

    llm = _llm_with(create)
    asyncio.run(
        llm.structured(stage="s", label="l", system="", user="", output=Answer, trace=trace)
    )
    assert seen == [(True, False)]
    assert (trace[0].pending, trace[0].ok) == (False, True)


def test_a_failed_or_cancelled_call_is_no_longer_pending():
    trace: list[LLMCall] = []

    async def fail(**_kw: object) -> None:
        raise _status_error(openai.InternalServerError, 500)

    asyncio.run(_expect_error(_llm_with(fail), trace))
    assert [(c.pending, c.ok) for c in trace] == [(False, False)] * 3

    trace = []

    async def hang(**_kw: object) -> None:
        raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(
            _llm_with(hang).structured(
                stage="s", label="l", system="", user="", output=Answer, trace=trace
            )
        )
    assert [(c.pending, c.ok) for c in trace] == [(False, False)]


async def _expect_error(llm: LLMClient, trace: list[LLMCall]) -> None:
    with pytest.raises(LLMError):
        await llm.structured(stage="s", label="l", system="", user="", output=Answer, trace=trace)
