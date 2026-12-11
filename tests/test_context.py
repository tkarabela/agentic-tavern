import asyncio
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from agentic_tavern.llm import context
from agentic_tavern.llm.client import LLMClient
from agentic_tavern.llm.context import (
    cut_warning,
    estimate_tokens,
    is_overflow_error,
    probe_context,
)
from agentic_tavern.settings import LLMConfig, Paths, load_settings


@pytest.fixture
def server():
    """A local HTTP server answering GET <path> with routes[path] as JSON (404 otherwise)."""
    routes: dict[str, object] = {}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path not in routes:
                self.send_error(404)
                return
            body = json.dumps(routes[self.path]).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format, *args):  # noqa: A002 - matches the overridden signature
            pass

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}/v1", routes
    httpd.shutdown()
    httpd.server_close()


def _probe(base: str, model: str = "m"):
    return probe_context(base, "key", model)


def test_probe_vllm(server):
    base, routes = server
    routes["/v1/models"] = {
        "data": [{"id": "other", "max_model_len": 4096}, {"id": "m", "max_model_len": 32768}]
    }
    assert _probe(base) == context.ContextInfo(32768, "vLLM /v1/models")


def test_probe_koboldcpp_before_its_llamacpp_emulation(server):
    base, routes = server
    routes["/v1/models"] = {"data": [{"id": "koboldcpp/x"}]}  # no max_model_len
    routes["/api/extra/true_max_context_length"] = {"value": 2048}
    routes["/props"] = {"default_generation_settings": {"n_ctx": 2048}}
    assert _probe(base) == context.ContextInfo(2048, "KoboldCpp")


def test_probe_llamacpp(server):
    base, routes = server
    routes["/props"] = {"default_generation_settings": {"n_ctx": 8192}}
    assert _probe(base) == context.ContextInfo(8192, "llama.cpp /props")


ROUTER_PROPS = {"role": "router", "default_generation_settings": {"params": None, "n_ctx": 0}}


def _router_model(model_id: str, *args: str, aliases: tuple[str, ...] = ()) -> dict:
    return {
        "id": model_id,
        "aliases": list(aliases),
        "status": {"value": "unloaded", "args": ["llama-server.exe", "--alias", model_id, *args]},
        "context_length": 262144,  # the model's training context, not what the slots get
    }


def test_probe_llamacpp_router_per_slot(server):
    base, routes = server
    routes["/props"] = ROUTER_PROPS
    routes["/v1/models"] = {
        "data": [
            _router_model("other", "--kv-unified-per-slot", "8192"),
            _router_model("m", "--kv-unified-per-slot", "32768", "--parallel", "4", "--kv-unified"),
        ]
    }
    assert _probe(base) == context.ContextInfo(32768, "llama.cpp router /v1/models")


@pytest.mark.parametrize(
    ("args", "expected"),
    [
        (("--ctx-size", "65536", "--parallel", "4"), 16384),  # split across the slots
        (("-c", "65536", "-np", "4", "--kv-unified"), 65536),  # unified: one slot can use it all
        (("--ctx-size", "8192"), 8192),
    ],
)
def test_probe_llamacpp_router_ctx_size(server, args, expected):
    base, routes = server
    routes["/props"] = ROUTER_PROPS
    routes["/v1/models"] = {"data": [_router_model("x", *args, aliases=("m",))]}
    assert _probe(base) == context.ContextInfo(expected, "llama.cpp router /v1/models")


def test_probe_llamacpp_router_unknown(server):
    base, routes = server
    routes["/props"] = ROUTER_PROPS
    routes["/v1/models"] = {"data": [_router_model("m", "--parallel", "4"), _router_model("n")]}
    assert _probe(base) is None  # no context argument: the training context applies, unknown here


def test_probe_litellm(server):
    base, routes = server
    routes["/model/info"] = {
        "data": [{"model_name": "m", "model_info": {"max_input_tokens": 128000}}]
    }
    assert _probe(base) == context.ContextInfo(128000, "LiteLLM /model/info")


def test_probe_litellm_alias_it_does_not_know(server):
    base, routes = server
    routes["/v1/models"] = {"data": [{"id": "m", "object": "model"}]}
    routes["/model/info"] = {
        "data": [{"model_name": "m", "model_info": {"max_input_tokens": None}}]
    }
    assert _probe(base) is None


def test_probe_unreachable():
    assert _probe("http://127.0.0.1:9/v1") is None


def test_cut_warning_known_context():
    # KoboldCpp at 2048 with max_tokens 600 keeps exactly 1448 prompt tokens (measured)
    msg = cut_warning(prompt_tokens=1448, max_tokens=600, estimate=2900, context=2048)
    assert msg == "kept 1448 of about 2900 prompt tokens (context 2048 - max_tokens 600)"
    assert not cut_warning(prompt_tokens=1200, max_tokens=600, estimate=1250, context=2048)


def test_cut_warning_unknown_context():
    assert "likely cut" in cut_warning(
        prompt_tokens=1448, max_tokens=600, estimate=3000, context=None
    )
    assert not cut_warning(prompt_tokens=2800, max_tokens=600, estimate=3000, context=None)
    assert not cut_warning(
        prompt_tokens=100, max_tokens=600, estimate=400, context=None
    )  # too small
    assert not cut_warning(prompt_tokens=None, max_tokens=600, estimate=3000, context=2048)


def test_estimate_tokens():
    assert estimate_tokens([{"role": "user", "content": "x" * 4000}]) == 1004


def test_overflow_errors():
    assert is_overflow_error(
        "BadRequestError: This model's maximum context length is 2048 tokens."
    )  # vLLM / OpenAI
    assert is_overflow_error(
        "the request exceeds the available context size, try increasing it"
    )  # llama.cpp
    assert is_overflow_error("litellm.ContextWindowExceededError: ...")
    assert not is_overflow_error("APIConnectionError: Connection error.")


def test_a_configured_context_size(tmp_path):
    paths = Paths.under(tmp_path)
    endpoints = '[planner]\nbase_url = "https://cloud.example"\nmodel = "big"\n'
    paths.config.parent.mkdir(parents=True, exist_ok=True)
    paths.config.write_text(
        endpoints
        + '[writer]\nbase_url = "http://localhost:5001/v1"\nmodel = "local"\ncontext = 32768\n'
    )
    planner, writer = load_settings(paths).models()
    assert writer.model == "local" and writer.context == 32768
    assert planner.context is None
    paths.config.parent.mkdir(parents=True, exist_ok=True)
    paths.config.write_text(endpoints + "[writer]\ncontext = 0\n")
    with pytest.raises(RuntimeError, match="context"):
        load_settings(paths)


def test_configured_context_skips_the_probe(monkeypatch):
    def boom(*_):
        raise AssertionError("should not probe")

    monkeypatch.setattr("agentic_tavern.llm.client.probe_context", boom)
    client = LLMClient(LLMConfig(base_url="http://x/v1", api_key="k", model="m", context=4096))
    info = asyncio.run(client.detect_context())
    assert info == context.ContextInfo(4096, "tavern.toml")
    assert client.describe()["context_low"]


def test_detect_context_probes_once(monkeypatch):
    calls = []

    def probe(*args):
        calls.append(args)
        return context.ContextInfo(32768, "vLLM /v1/models")

    monkeypatch.setattr("agentic_tavern.llm.client.probe_context", probe)
    client = LLMClient(LLMConfig(base_url="http://x/v1", api_key="k", model="m"))

    async def twice():
        await asyncio.gather(client.detect_context(), client.detect_context())

    asyncio.run(twice())
    assert len(calls) == 1
    assert client.describe()["context"] == 32768
    assert not client.describe()["context_low"]


def test_requests_identify_the_engine():
    """Both the context probe (urllib) and the OpenAI client send ``User-Agent: AgenticTavern``."""
    agents: list[str | None] = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            agents.append(self.headers.get("User-Agent"))
            body = json.dumps({"object": "list", "data": [{"id": "m", "object": "model"}]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format, *args):  # noqa: A002 - matches the overridden signature
            pass

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        base = f"http://127.0.0.1:{httpd.server_address[1]}/v1"
        _probe(base)
        llm = LLMClient(LLMConfig(base_url=base, api_key="k", model="m", role="planner"))
        assert asyncio.run(llm.check_status())["status"] == "ok"
    finally:
        httpd.shutdown()
        httpd.server_close()
    assert len(agents) >= 2 and set(agents) == {context.USER_AGENT} == {"AgenticTavern"}
