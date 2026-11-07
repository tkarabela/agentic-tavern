"""LLM endpoint configuration.

Two model roles exist:

- ``planner`` — the rational model: ingestion and every JSON / decision role in the game loop.
- ``writer``  — the artistic model: writes the story prose as plain text.

Resolution order for each role (first hit wins):

- planner: ``models.toml [planner]`` → ``LLM_*`` env vars → ``llm-access.txt``
- writer:  ``models.toml [writer]``  → ``WRITER_*`` env vars → ``llm-access-local.txt`` → the planner
"""

import os
import tomllib
from dataclasses import dataclass, field, replace
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = Path(os.environ.get("TAVERN_DATA_DIR", PROJECT_ROOT / "data"))
RUNS_DIR = Path(os.environ.get("TAVERN_RUNS_DIR", PROJECT_ROOT / "runs"))
CACHE_DIR = Path(os.environ.get("TAVERN_CACHE_DIR", PROJECT_ROOT / "cache"))
GAMES_DIR = Path(os.environ.get("TAVERN_GAMES_DIR", PROJECT_ROOT / "games"))
MODELS_FILE = Path(os.environ.get("TAVERN_MODELS_FILE", PROJECT_ROOT / "models.toml"))

_ACCESS_FILE_KEYS = {
    "litellm instance": "base_url",
    "base url": "base_url",
    "host": "base_url",
    "api key": "api_key",
    "model name": "model",
    "model": "model",
}


@dataclass(frozen=True)
class LLMConfig:
    base_url: str
    api_key: str
    model: str
    role: str = "planner"
    source: str = ""  # where the config came from, for display
    temperature: float | None = None  # None = use the caller's default
    max_tokens: int | None = None
    stop: tuple[str, ...] = ()
    extra: dict = field(default_factory=dict)  # sent as extra_body (backend-specific samplers)
    # Per-stage overrides, e.g. {"interpreter": {"extra": {"reasoning": {"effort": "low"}}, "temperature": 0.2}}.
    # Keys are LLM stage names (interpreter, director, actor, adjudicator, continuity, ...); "extra" is deep-merged.
    roles: dict = field(default_factory=dict)


def _parse_access_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for line in path.read_text(encoding="utf-8").splitlines():
        if ":" not in line:
            continue
        key, _, value = line.partition(":")
        name = _ACCESS_FILE_KEYS.get(key.strip().lower())
        if name:
            values[name] = value.strip()
    return values


def _normalize_url(url: str) -> str:
    url = url.rstrip("/")
    return url if url.endswith("/v1") else url + "/v1"


def _from_values(values: dict, role: str, source: str) -> LLMConfig | None:
    base_url, model = values.get("base_url"), values.get("model")
    if not (base_url and model):
        return None
    api_key = values.get("api_key") or (os.environ.get(values["api_key_env"], "") if values.get("api_key_env") else "")
    return LLMConfig(
        base_url=_normalize_url(base_url),
        api_key=api_key or "none",  # local servers usually accept anything
        model=model,
        role=role,
        source=source,
        temperature=values.get("temperature"),
        max_tokens=values.get("max_tokens"),
        stop=tuple(values.get("stop") or ()),
        extra=dict(values.get("extra") or {}),
    )


def _from_env(prefix: str, role: str) -> LLMConfig | None:
    values = {k: os.environ.get(f"{prefix}_{k.upper()}") for k in ("base_url", "api_key", "model")}
    return _from_values({k: v for k, v in values.items() if v}, role, f"{prefix}_* env")


def _models_file(path: Path) -> dict:
    if not path.exists():
        return {}
    with path.open("rb") as f:
        return tomllib.load(f)


def load_models(models_file: Path | None = None, root: Path | None = None) -> dict[str, LLMConfig]:
    """Resolve the ``planner`` and ``writer`` configs (the writer falls back to the planner)."""
    root = root or PROJECT_ROOT
    table = _models_file(models_file or MODELS_FILE)

    planner = (
        _from_values(table.get("planner", {}), "planner", "models.toml")
        or _from_env("LLM", "planner")
        or _from_values(_parse_access_file(root / "llm-access.txt"), "planner", "llm-access.txt")
    )
    if not planner:
        raise RuntimeError(
            "LLM config missing: add [planner] to models.toml, set LLM_BASE_URL / LLM_API_KEY / LLM_MODEL, "
            "or provide llm-access.txt"
        )
    planner = replace(planner, roles=dict(table.get("planner", {}).get("roles") or {}))
    writer = (
        _from_values(table.get("writer", {}), "writer", "models.toml")
        or _from_env("WRITER", "writer")
        or _from_values(_parse_access_file(root / "llm-access-local.txt"), "writer", "llm-access-local.txt")
        or replace(planner, role="writer", source=f"planner fallback ({planner.source})", roles={})
    )
    writer = replace(writer, roles=dict(table.get("writer", {}).get("roles") or {}))
    return {"planner": planner, "writer": writer}


def load_llm_config() -> LLMConfig:
    """The planner config (used by ingestion)."""
    return load_models()["planner"]
