"""TASK-103: a provider kind per model, one ``thinking`` setting translated for it, and the Anthropic transport
(no network: request bodies, stubbed SDK answers)."""

import asyncio
import logging
from types import SimpleNamespace
from typing import Any

import httpx2 as httpx
import openai
import pytest
from pydantic import BaseModel

from agentic_tavern.llm import anthropic_api as A
from agentic_tavern.llm.client import LLMClient, LLMConfigError, LLMError
from agentic_tavern.llm.thinking import translate
from agentic_tavern.settings import LLMConfig, Paths, Settings, SettingsError, load_settings


class Answer(BaseModel):
    text: str = ""


def _load(tmp_path, text: str) -> Settings:
    paths = Paths.under(tmp_path)
    paths.config.parent.mkdir(parents=True, exist_ok=True)
    paths.config.write_text(text, encoding="utf-8")
    return load_settings(paths)


# --- settings -------------------------------------------------------------------------------------------------


def test_a_named_provider_needs_no_endpoint_and_reads_its_own_key(tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "a-key")
    monkeypatch.setenv("OPENCODE_API_KEY", "o-key")
    monkeypatch.setenv("OPENROUTER_API_KEY", "r-key")
    settings = _load(
        tmp_path,
        '[models.claude]\nprovider = "anthropic"\nmodel = "claude-haiku-5-5"\n'
        '[models.go]\nprovider = "opencode-go"\nmodel = "deepseek-v4.1-flash"\n'
        '[models.or]\nprovider = "openrouter"\nmodel = "x/y:free"\n'
        '[planner]\nuse = "go"\n[planner.roles.director]\nuse = "claude"\n[planner.roles.actor]\nuse = "or"\n',
    )
    planner, _ = settings.models()
    assert (planner.provider, planner.base_url, planner.api_key) == (
        "opencode-go",
        "https://opencode.ai/inference/go/openai/v1",
        "o-key",
    )
    claude, router = planner.routes["director"], planner.routes["actor"]
    assert (claude.provider, claude.base_url, claude.api_key) == (
        "anthropic",
        "https://api.anthropic.com",  # the SDK adds /v1 itself
        "a-key",
    )
    assert (router.base_url, router.api_key) == ("https://openrouter.ai/api/v1", "r-key")


def test_an_existing_config_reads_as_before(tmp_path):
    planner, _ = _load(tmp_path, '[planner]\nbase_url = "http://x:8080"\nmodel = "m"\n').models()
    assert planner.provider == "openai-compatible" and planner.base_url == "http://x:8080/v1"
    assert planner.thinking is None and planner.server == "" and planner.thinking_levels == {}
    assert planner.api_key == "none"


def test_api_key_env_still_wins_over_the_provider_s_variable(tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "default")
    monkeypatch.setenv("MY_KEY", "mine")
    planner, _ = _load(
        tmp_path, '[planner]\nprovider = "anthropic"\nmodel = "m"\napi_key_env = "MY_KEY"\n'
    ).models()
    assert planner.api_key == "mine"


@pytest.mark.parametrize(
    ("text", "match"),
    [
        (
            '[planner]\nprovider = "azure"\nmodel = "m"\n',
            r"provider must be one of openai-compatible",
        ),
        ('[models.local]\nmodel = "m"\n', r"needs base_url \(or a provider with its own endpoint"),
        (
            '[planner]\nbase_url = "http://x"\nmodel = "m"\nthinking = "lots"\n',
            r"thinking must be one of off",
        ),
        (
            '[planner]\nbase_url = "http://x"\nmodel = "m"\n[planner.roles.actor]\nthinking = true\n',
            r"\[planner\.roles\.actor\]: thinking must be",
        ),
        (
            '[planner]\nbase_url = "http://x"\nmodel = "m"\nthinking_levels = { huge = "xhigh" }\n',
            r"thinking_levels maps a level",
        ),
        (
            '[planner]\nbase_url = "http://x"\nmodel = "m"\nserver = "ollama"\n',
            r"server must be one of",
        ),
        (
            '[models.c]\nprovider = "anthropic"\nmodel = "m"\n[planner]\nuse = "c"\nprovider = "openrouter"\n',
            r"provider beside use",
        ),
    ],
)
def test_invalid_provider_settings_say_what_is_wrong(tmp_path, text, match):
    with pytest.raises(SettingsError, match=match):
        _load(tmp_path, text).models()


# --- the translation --------------------------------------------------------------------------------------------


# The tuned cloud profile as tavern.example.toml wrote it by hand for opencode go through LiteLLM (0.6.9)
LITELLM_OFF = {"thinking": {"type": "disabled"}, "allowed_openai_params": ["thinking"]}
LITELLM_LOW = {"reasoning_effort": "low", "allowed_openai_params": ["reasoning_effort"]}


@pytest.mark.parametrize(
    ("level", "provider", "server", "model", "fields", "sent"),
    [
        # TASK-103 Acceptance 2: the words the example config used by hand
        ("off", "openai-compatible", "litellm", "m", LITELLM_OFF, "off"),
        ("low", "openai-compatible", "litellm", "m", LITELLM_LOW, "low"),
        ("off", "openrouter", "", "m", {"reasoning": {"enabled": False}}, "off"),
        ("low", "openrouter", "", "m", {"reasoning": {"effort": "low"}}, "low"),
        ("max", "openrouter", "", "m", {"reasoning": {"effort": "xhigh"}}, "xhigh"),
        (
            "off",
            "openai-compatible",
            "llama.cpp",
            "m",
            {"chat_template_kwargs": {"enable_thinking": False}},
            "off",
        ),
        (
            "medium",
            "openai-compatible",
            "llama.cpp",
            "m",
            {"chat_template_kwargs": {"enable_thinking": True, "reasoning_effort": "medium"}},
            "medium",
        ),
        ("low", "openai-compatible", "koboldcpp", "m", {"reasoning_effort": "low"}, "low"),
        ("off", "openai-compatible", "openai", "m", {"reasoning_effort": "none"}, "off"),
        # opencode go natively: the same words as through LiteLLM, without the allow-list
        ("off", "opencode-go", "", "m", {"thinking": {"type": "disabled"}}, "off"),
        ("high", "opencode-go", "", "m", {"reasoning_effort": "high"}, "high"),
        # Anthropic
        ("off", "anthropic", "", "claude-haiku-5-5", {"thinking": {"type": "disabled"}}, "off"),
        (
            "off",
            "anthropic",
            "",
            "claude-sonnet-5-5",
            {"thinking": {"type": "between_tools"}},
            "off",
        ),
        (
            "off",
            "anthropic",
            "",
            "claude-opus-5-5",
            {"thinking": {"type": "adaptive"}, "output_config": {"effort": "low"}},
            "low",
        ),
        (
            "minimal",
            "anthropic",
            "",
            "claude-haiku-5-5",
            {"thinking": {"type": "adaptive"}, "output_config": {"effort": "low"}},
            "low",
        ),
        (
            "xhigh",
            "anthropic",
            "",
            "claude-sonnet-5-5",
            {"thinking": {"type": "adaptive"}, "output_config": {"effort": "xhigh"}},
            "xhigh",
        ),
    ],
)
def test_thinking_is_sent_in_each_provider_s_words(level, provider, server, model, fields, sent):
    thinking = translate(level, provider=provider, model=model, server=server)
    assert thinking.fields == fields and thinking.sent == sent
    assert bool(thinking.note) == (sent != level)


def test_no_thinking_setting_sends_nothing():
    assert translate(None, provider="anthropic", model="claude-opus-5-5").fields == {}


def test_a_model_s_own_level_names_are_used():
    """Qwen3.8's template takes low, medium and xhigh; its default is xhigh (2026-11-09)."""
    thinking = translate(
        "high", provider="openai-compatible", model="q", server="llama.cpp", names={"high": "xhigh"}
    )
    assert thinking.fields["chat_template_kwargs"]["reasoning_effort"] == "xhigh"


def test_an_unrecognised_server_says_the_thinking_was_sent_blind():
    assert "not recognised" in translate("low", provider="openai-compatible", model="m").note


# --- the client ---------------------------------------------------------------------------------------------------


def client_recording(**config: Any) -> tuple[LLMClient, list[dict]]:
    """An LLMClient whose requests fail after being recorded."""
    llm = LLMClient(LLMConfig(base_url="http://llm.test/v1", api_key="k", model="m", **config))
    sent: list[dict] = []

    async def create(**kw: object) -> None:
        sent.append(kw)
        raise RuntimeError("recorded")

    llm._client = SimpleNamespace(  # type: ignore[assignment]  # a stub in place of AsyncOpenAI
        chat=SimpleNamespace(completions=SimpleNamespace(create=create))
    )
    return llm, sent


def test_a_stage_s_thinking_goes_over_the_model_s_and_under_its_extra():
    llm, _ = client_recording(
        server="litellm",
        thinking="low",
        roles={
            "interpreter": {"thinking": "off"},
            "director": {"thinking": "off", "extra": {"thinking": {"type": "enabled"}}},
        },
    )
    assert llm.params("actor", 0.4, 100)["extra_body"] == LITELLM_LOW
    assert llm.params("interpreter", 0.4, 100)["extra_body"] == LITELLM_OFF
    # a hand-written extra still wins, key by key
    assert llm.params("director", 0.4, 100)["extra_body"] == {
        "thinking": {"type": "enabled"},
        "allowed_openai_params": ["thinking"],
    }


def test_without_thinking_the_request_is_unchanged():
    """TASK-103 Acceptance 1: a config without the new keys sends what it sent before."""
    llm, _ = client_recording(extra={"min_p": 0.05})
    assert llm.params("writer", 0.9, 700) == {
        "temperature": 0.9,
        "max_tokens": 700,
        "extra_body": {"min_p": 0.05},
    }


def test_the_trace_keeps_the_level_asked_and_the_level_sent():
    llm, _ = client_recording(provider="openrouter", thinking="max")
    trace: list = []
    with pytest.raises(LLMError):
        asyncio.run(llm.prose(stage="writer", label="l", messages=[], trace=trace, retries=0))
    assert trace[0].thinking == "max (sent xhigh)"


def test_opencode_go_gets_its_own_session_header():
    llm, sent = client_recording(provider="opencode-go")
    with pytest.raises(LLMError):
        asyncio.run(
            llm.prose(stage="w", label="l", messages=[], trace=[], retries=0, session="game-1234")
        )
    assert sent[0]["extra_headers"]["x-opencode-session"] == "game-1234"


def _answering(llm: LLMClient, content: str, usage: dict) -> None:
    async def create(**_kw: object) -> Any:
        return SimpleNamespace(
            model="m",
            system_fingerprint=None,
            choices=[
                SimpleNamespace(
                    finish_reason="stop",
                    message=SimpleNamespace(content=content, reasoning_content=None),
                )
            ],
            usage=SimpleNamespace(**usage),
        )

    llm._client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))  # type: ignore[assignment]


def test_thinking_asked_off_that_still_thinks_is_warned_about_once(caplog):
    """TASK-103.4: the server ignored the form sent (planted: 900 reasoning tokens with thinking off)."""
    llm, _ = client_recording(server="litellm", thinking="off")
    _answering(
        llm,
        '{"text": "x"}',
        {
            "prompt_tokens": 10,
            "completion_tokens": 1000,
            "prompt_tokens_details": None,
            "completion_tokens_details": SimpleNamespace(reasoning_tokens=900),
        },
    )
    with caplog.at_level(logging.WARNING):
        for _ in range(2):
            asyncio.run(
                llm.structured(
                    stage="actor", label="l", system="", user="", output=Answer, trace=[]
                )
            )
    warnings = [r for r in caplog.records if "spent about 900 tokens thinking" in r.getMessage()]
    assert len(warnings) == 1


def test_thinking_off_that_does_not_think_is_quiet(caplog):
    llm, _ = client_recording(server="litellm", thinking="off")
    _answering(
        llm,
        '{"text": "x"}',
        {
            "prompt_tokens": 10,
            "completion_tokens": 8,
            "prompt_tokens_details": None,
            "completion_tokens_details": None,
        },
    )
    with caplog.at_level(logging.WARNING):
        asyncio.run(
            llm.structured(stage="actor", label="l", system="", user="", output=Answer, trace=[])
        )
    assert not [r for r in caplog.records if "thinking" in r.getMessage()]


# --- the Anthropic transport ------------------------------------------------------------------------------------


def test_an_openai_request_becomes_a_messages_request():
    body = A.messages_request(
        {
            "model": "claude-haiku-5-5",
            "max_tokens": 900,
            "temperature": 0.4,
            "stop": ["\nUser:", " "],
            "messages": [
                {"role": "system", "content": "rules"},
                {"role": "user", "content": "the scene"},
                {"role": "user", "content": "now the JSON"},
            ],
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "s", "schema": {"type": "object"}},
            },
            "extra_body": {
                "prompt_cache_key": "g-actor",
                "thinking": {"type": "adaptive"},
                "output_config": {"effort": "low"},
            },
            "extra_headers": {"x-session-id": "g1234567"},
            "stream_options": {"include_usage": True},
        }
    )
    assert body["model"] == "claude-haiku-5-5" and body["max_tokens"] == 900
    assert body["messages"] == [
        {
            "role": "user",
            "content": [
                {"type": "text", "text": "the scene"},
                {"type": "text", "text": "now the JSON"},
            ],
        }
    ]
    assert body["extra_headers"] == {"x-session-id": "g1234567"}
    assert body["extra_body"] == {
        "cache_control": {"type": "ephemeral"},
        "system": "rules",
        "stop_sequences": ["\nUser:"],  # a blank stop sequence is refused by the API
        "output_config": {
            "format": {"type": "json_schema", "schema": {"type": "object"}},
            "effort": "low",
        },
        "thinking": {"type": "adaptive"},
    }


def test_json_object_mode_and_a_prefill():
    body = A.messages_request(
        {
            "model": "m",
            "max_tokens": 9,
            "messages": [{"role": "user", "content": "q"}],
            "response_format": {"type": "json_object"},
        }
    )
    assert "output_config" not in body["extra_body"]
    with pytest.raises(ValueError, match="prefill"):
        A.messages_request(
            {
                "model": "m",
                "max_tokens": 9,
                "messages": [
                    {"role": "user", "content": "q"},
                    {"role": "assistant", "content": "{"},
                ],
            }
        )


def _message(stop_reason: str, *blocks: object, details: object = None) -> Any:
    return SimpleNamespace(
        id="msg_1",
        model="claude-haiku-5-5",
        stop_reason=stop_reason,
        stop_details=details,
        content=list(blocks),
        usage=SimpleNamespace(
            input_tokens=100,
            cache_read_input_tokens=900,
            cache_creation_input_tokens=0,
            output_tokens=40,
        ),
    )


def test_a_messages_answer_reads_as_a_completion():
    done = A.completion(
        _message(
            "max_tokens",
            SimpleNamespace(type="thinking", thinking=""),
            SimpleNamespace(type="text", text='{"text": '),
            SimpleNamespace(type="text", text='"x"}'),
        )
    )
    choice = done.choices[0]
    assert choice.message.content == '{"text": "x"}' and choice.finish_reason == "length"
    assert done.usage is not None
    assert (done.usage.prompt_tokens, done.usage.completion_tokens) == (1000, 40)
    assert done.usage.prompt_tokens_details is not None
    assert done.usage.prompt_tokens_details.cached_tokens == 900


def test_a_refusal_is_an_error_naming_its_category():
    with pytest.raises(A.RefusalError, match=r"refused by the model \(cyber\)"):
        A.completion(
            _message("refusal", details=SimpleNamespace(category="cyber", explanation=None))
        )


def _anthropic_status(code: int) -> Exception:
    import anthropic

    request = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    return anthropic.APIStatusError("no", response=httpx.Response(code, request=request), body=None)


@pytest.mark.parametrize(
    ("code", "cls"),
    [
        (401, openai.AuthenticationError),
        (404, openai.NotFoundError),
        (429, openai.RateLimitError),
        (529, openai.InternalServerError),
    ],
)
def test_anthropic_errors_become_the_openai_errors_the_client_handles(code, cls):
    assert isinstance(A.openai_error(_anthropic_status(code)), cls)  # pyrefly: ignore[bad-argument-type]


def anthropic_client(events: list | None = None, message: Any = None, exc: Exception | None = None):
    """An anthropic-provider LLMClient whose SDK answers with ``message`` / a stream of ``events`` / raises."""
    llm = LLMClient(
        LLMConfig(
            base_url="https://api.anthropic.com",
            api_key="k",
            model="claude-haiku-5-5",
            provider="anthropic",
        )
    )
    sent: list[dict] = []

    async def create(**kw: Any) -> Any:
        sent.append(kw)
        if exc is not None:
            raise exc
        if kw.get("stream"):

            async def stream():
                for event in events or []:
                    yield event

            return stream()
        return message

    assert llm._anthropic is not None
    llm._anthropic.client = SimpleNamespace(messages=SimpleNamespace(create=create))  # type: ignore[assignment]
    return llm, sent


def test_an_anthropic_structured_call_end_to_end():
    llm, sent = anthropic_client(
        message=_message("end_turn", SimpleNamespace(type="text", text='{"text": "hi"}'))
    )
    trace: list = []
    answer = asyncio.run(
        llm.structured(
            stage="actor",
            label="l",
            system="sys",
            user="u",
            output=Answer,
            trace=trace,
            session="game-1234",
        )
    )
    assert answer.text == "hi" and trace[0].ok and trace[0].cached_tokens == 900
    assert (
        sent[0]["extra_body"]["system"].startswith("sys")
        and "prompt_cache_key" not in sent[0]["extra_body"]
    )


def test_an_anthropic_prose_call_streams():
    def ev(**kw: Any) -> Any:
        return SimpleNamespace(**kw)

    events = [
        ev(
            type="message_start",
            message=ev(model="claude-haiku-5-5", usage=ev(input_tokens=50, output_tokens=1)),
        ),
        ev(type="content_block_delta", delta=ev(type="thinking_delta", thinking="hm")),
        ev(type="content_block_delta", delta=ev(type="text_delta", text="The door ")),
        ev(type="content_block_delta", delta=ev(type="text_delta", text="opens.")),
        ev(type="message_delta", delta=ev(stop_reason="end_turn"), usage=ev(output_tokens=30)),
        ev(type="message_stop"),
    ]
    llm, _ = anthropic_client(events=events)
    trace: list = []
    text = asyncio.run(
        llm.prose(
            stage="writer", label="l", messages=[{"role": "user", "content": "go"}], trace=trace
        )
    )
    assert text == "The door opens."
    assert (trace[0].prompt_tokens, trace[0].completion_tokens, trace[0].reasoning) == (
        50,
        30,
        "hm",
    )
    assert trace[0].served_model == "claude-haiku-5-5"


def test_a_wrong_anthropic_key_is_a_configuration_error():
    llm, _ = anthropic_client(exc=_anthropic_status(401))
    with pytest.raises(LLMConfigError, match="authentication failed"):
        asyncio.run(
            llm.structured(stage="s", label="l", system="", user="", output=Answer, trace=[])
        )


def test_a_listed_model_gets_the_nearest_effort_it_takes():
    """opencode go lists each model's efforts: DeepSeek V4.1 Flash takes low, high and max (2026-12-11)."""
    offered = ("low", "high", "max")
    medium = translate(
        "medium", provider="opencode-go", model="deepseek-v4.1-flash", offered=offered
    )
    assert medium.fields == {"reasoning_effort": "high"} and medium.sent == "high" and medium.note
    xhigh = translate("xhigh", provider="opencode-go", model="deepseek-v4.1-flash", offered=offered)
    assert xhigh.fields == {"reasoning_effort": "max"}
    low = translate("low", provider="opencode-go", model="deepseek-v4.1-flash", offered=offered)
    assert low.fields == {"reasoning_effort": "low"} and not low.note


def test_the_listed_efforts_and_context_are_read_from_the_model_list(monkeypatch):
    from agentic_tavern.llm import context as C

    listing = {
        "data": [
            {
                "id": "deepseek-v4.1-flash",
                "limit": {"context": 1000000, "output": 384000},
                "capabilities": {
                    "reasoning": {"supported": True, "effort": ["low", "high", "max"]}
                },
            }
        ]
    }
    monkeypatch.setattr(C, "_get_json", lambda _url, _key: listing)
    listed = C.probe_listed_model("https://x/v1", "k", "deepseek-v4.1-flash", "opencode-go")
    assert listed.efforts == ("low", "high", "max")
    assert listed.context is not None and listed.context.tokens == 1000000


def test_a_model_whose_reasoning_is_mandatory_gets_its_least_effort_for_off():
    """OpenRouter lists ``reasoning.mandatory`` and refuses ``enabled: false`` for such a model (2026-12-11: "Reasoning
    is mandatory for this endpoint and cannot be disabled")."""
    offered = ("max", "xhigh", "high", "medium", "low", "minimal")
    off = translate("off", provider="openrouter", model="m", offered=offered, mandatory=True)
    assert off.fields == {"reasoning": {"effort": "minimal"}} and off.sent == "minimal" and off.note
    assert translate("max", provider="openrouter", model="m", offered=offered).fields == {
        "reasoning": {"effort": "max"}
    }


def test_a_short_answer_that_thought_despite_off_is_warned_about(caplog):
    """The planted mismatch of 2026-12-11: opencode go addressed as llama.cpp ignored ``enable_thinking`` and spent
    86 to 149 reasoning tokens on a short answer, under the threshold for hidden thinking."""
    llm, _ = client_recording(server="llama.cpp", thinking="off")
    _answering(
        llm,
        '{"text": "x"}',
        {
            "prompt_tokens": 10,
            "completion_tokens": 150,
            "prompt_tokens_details": None,
            "completion_tokens_details": SimpleNamespace(reasoning_tokens=86),
        },
    )
    with caplog.at_level(logging.WARNING):
        asyncio.run(
            llm.structured(stage="actor", label="l", system="", user="", output=Answer, trace=[])
        )
    assert [r for r in caplog.records if "spent about 86 tokens thinking" in r.getMessage()]


def test_a_writer_without_its_own_model_still_takes_its_thinking(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "k")
    planner, writer = _load(
        tmp_path,
        '[planner]\nprovider = "openrouter"\nmodel = "m"\nthinking = "low"\n[writer]\nthinking = "off"\n',
    ).models()
    assert (
        planner.thinking == "low" and writer.thinking == "off" and writer.provider == "openrouter"
    )


@pytest.mark.parametrize("provider", ["anthropic", "openrouter", "opencode-go"])
def test_an_inline_api_key_serves_every_named_provider(tmp_path, monkeypatch, provider):
    for var in ("ANTHROPIC_API_KEY", "OPENROUTER_API_KEY", "OPENCODE_API_KEY"):
        monkeypatch.delenv(var, raising=False)
    planner, _ = _load(
        tmp_path, f'[planner]\nprovider = "{provider}"\nmodel = "m"\napi_key = "inline"\n'
    ).models()
    assert planner.api_key == "inline"


@pytest.mark.parametrize(
    ("provider", "var"),
    [
        ("anthropic", "ANTHROPIC_API_KEY"),
        ("openrouter", "OPENROUTER_API_KEY"),
        ("opencode-go", "OPENCODE_API_KEY"),
    ],
)
def test_a_named_provider_without_a_key_is_a_settings_error(tmp_path, monkeypatch, provider, var):
    monkeypatch.delenv(var, raising=False)
    with pytest.raises(
        SettingsError,
        match=rf"\[models\.c\]: no key for provider '{provider}': set the env var {var}",
    ):
        _load(tmp_path, f'[models.c]\nprovider = "{provider}"\nmodel = "m"\n[planner]\nuse = "c"\n')
    monkeypatch.delenv("MY_KEY", raising=False)
    with pytest.raises(SettingsError, match=r"set the env var MY_KEY"):
        _load(
            tmp_path, f'[planner]\nprovider = "{provider}"\nmodel = "m"\napi_key_env = "MY_KEY"\n'
        )


def test_a_local_server_still_needs_no_key(tmp_path):
    planner, _ = _load(
        tmp_path, '[planner]\nbase_url = "http://localhost:8080"\nmodel = "m"\n'
    ).models()
    assert planner.api_key == "none"
