"""LLM endpoint configuration.

Environment variables win; otherwise ``llm-access.txt`` in the project root is parsed.
"""

import os
from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = Path(os.environ.get("TAVERN_DATA_DIR", PROJECT_ROOT / "data"))
RUNS_DIR = Path(os.environ.get("TAVERN_RUNS_DIR", PROJECT_ROOT / "runs"))
CACHE_DIR = Path(os.environ.get("TAVERN_CACHE_DIR", PROJECT_ROOT / "cache"))

_ACCESS_FILE_KEYS = {
    "litellm instance": "base_url",
    "base url": "base_url",
    "api key": "api_key",
    "model name": "model",
    "model": "model",
}


@dataclass(frozen=True)
class LLMConfig:
    base_url: str
    api_key: str
    model: str


def _parse_access_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for line in path.read_text(encoding="utf-8").splitlines():
        if ":" not in line:
            continue
        key, _, value = line.partition(":")
        field = _ACCESS_FILE_KEYS.get(key.strip().lower())
        if field:
            values[field] = value.strip()
    return values


def load_llm_config() -> LLMConfig:
    file_values = _parse_access_file(PROJECT_ROOT / "llm-access.txt")
    base_url = os.environ.get("LLM_BASE_URL") or file_values.get("base_url")
    api_key = os.environ.get("LLM_API_KEY") or file_values.get("api_key")
    model = os.environ.get("LLM_MODEL") or file_values.get("model")
    if not (base_url and api_key and model):
        raise RuntimeError(
            "LLM config missing: set LLM_BASE_URL / LLM_API_KEY / LLM_MODEL or provide llm-access.txt"
        )
    base_url = base_url.rstrip("/")
    if not base_url.endswith("/v1"):
        base_url += "/v1"
    return LLMConfig(base_url=base_url, api_key=api_key, model=model)
