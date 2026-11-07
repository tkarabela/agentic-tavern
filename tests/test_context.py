import asyncio
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from agentic_tavern import context
from agentic_tavern.config import LLMConfig, load_models
from agentic_tavern.context import cut_warning, estimate_tokens, is_overflow_error, probe_context
from agentic_tavern.llm import LLMClient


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


def test_context_from_models_toml_applies_to_access_file_endpoint(tmp_path, monkeypatch):
    for key in ("LLM_BASE_URL", "LLM_API_KEY", "LLM_MODEL", "WRITER_BASE_URL", "WRITER_MODEL"):
        monkeypatch.delenv(key, raising=False)
    (tmp_path / "llm-access.txt").write_text("Host: https://cloud.example\nModel name: big\n")
    (tmp_path / "llm-access-local.txt").write_text("host: http://localhost:5001/v1\nmodel: local\n")
    toml = tmp_path / "models.toml"
    toml.write_text("[writer]\ncontext = 32768\n")
    cfg = load_models(toml, root=tmp_path)
    assert cfg["writer"].model == "local"
    assert cfg["writer"].context == 32768
    assert cfg["planner"].context is None
    toml.write_text("[writer]\ncontext = 0\n")
    with pytest.raises(RuntimeError, match="context"):
        load_models(toml, root=tmp_path)


def test_configured_context_skips_the_probe(monkeypatch):
    def boom(*_):
        raise AssertionError("should not probe")

    monkeypatch.setattr("agentic_tavern.llm.probe_context", boom)
    client = LLMClient(LLMConfig(base_url="http://x/v1", api_key="k", model="m", context=4096))
    info = asyncio.run(client.detect_context())
    assert info == context.ContextInfo(4096, "models.toml")
    assert client.describe()["context_low"]


def test_detect_context_probes_once(monkeypatch):
    calls = []

    def probe(*args):
        calls.append(args)
        return context.ContextInfo(32768, "vLLM /v1/models")

    monkeypatch.setattr("agentic_tavern.llm.probe_context", probe)
    client = LLMClient(LLMConfig(base_url="http://x/v1", api_key="k", model="m"))

    async def twice():
        await asyncio.gather(client.detect_context(), client.detect_context())

    asyncio.run(twice())
    assert len(calls) == 1
    assert client.describe()["context"] == 32768
    assert not client.describe()["context_low"]
