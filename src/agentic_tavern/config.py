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
PLAYERS_DIR = Path(os.environ.get("TAVERN_PLAYERS_DIR", PROJECT_ROOT / "players"))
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
    timeout: float | None = (
        None  # seconds without data before a request fails; None = llm.TIMEOUT_S (240)
    )
    context: int | None = (
        None  # the server's context size in tokens; None = ask the server (context.py)
    )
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
    api_key = values.get("api_key") or (
        os.environ.get(values["api_key_env"], "") if values.get("api_key_env") else ""
    )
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
        timeout=float(values["timeout"]) if values.get("timeout") else None,
        context=_context(values),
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
    planner = replace(
        planner,
        roles=dict(table.get("planner", {}).get("roles") or {}),
        timeout=_timeout(table.get("planner", {})) or planner.timeout,
        context=_context(table.get("planner", {})) or planner.context,
    )
    writer = (
        _from_values(table.get("writer", {}), "writer", "models.toml")
        or _from_env("WRITER", "writer")
        or _from_values(
            _parse_access_file(root / "llm-access-local.txt"), "writer", "llm-access-local.txt"
        )
        or replace(planner, role="writer", source=f"planner fallback ({planner.source})", roles={})
    )
    writer = replace(
        writer,
        roles=dict(table.get("writer", {}).get("roles") or {}),
        timeout=_timeout(table.get("writer", {})) or writer.timeout,
        context=_context(table.get("writer", {})) or writer.context,
    )  # a planner fallback keeps the planner's
    return {"planner": planner, "writer": writer}


def _timeout(section: dict) -> float | None:
    """A section's timeout applies whichever source supplied the endpoint (like its roles)."""
    return float(section["timeout"]) if section.get("timeout") else None


def _context(section: dict) -> int | None:
    """``context = N`` overrides what the server reports (or stands in when it reports nothing), like timeout."""
    value = section.get("context")
    if value is None:
        return None
    if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
        raise RuntimeError(
            f"models.toml: context must be a whole number of tokens > 0, got {value!r}"
        )
    return value


_CONFIG_ENV = (
    "LLM_BASE_URL",
    "LLM_API_KEY",
    "LLM_MODEL",
    "WRITER_BASE_URL",
    "WRITER_API_KEY",
    "WRITER_MODEL",
)


def models_fingerprint(models_file: Path | None = None, root: Path | None = None) -> tuple:
    """Changes whenever a source ``load_models`` reads changes, so a long-lived client can pick up fixed settings."""
    root = root or PROJECT_ROOT
    files = (models_file or MODELS_FILE, root / "llm-access.txt", root / "llm-access-local.txt")
    stats: list[tuple[str, int | None, int | None]] = []
    for path in files:
        try:
            st = path.stat()
        except OSError:
            stats.append((str(path), None, None))
        else:
            stats.append((str(path), st.st_mtime_ns, st.st_size))
    return (*stats, *(os.environ.get(k) for k in _CONFIG_ENV))


def load_llm_config() -> LLMConfig:
    """The planner config (used by ingestion)."""
    return load_models()["planner"]


@dataclass(frozen=True)
class GameSettings:
    """Engine knobs from ``models.toml [game]`` (see models.example.toml for what they cost in context)."""

    actor_recent_events: int = (
        80  # an actor sees at most this many of the most recent events it knows ...
    )
    actor_event_chunk: int = (
        20  # ... older ones are dropped this many at a time (keeps the prompt prefix cacheable) ...
    )
    actor_own_events: int = 20  # ... plus this many dropped events it took part in itself


def load_game_settings(models_file: Path | None = None) -> GameSettings:
    table = dict(_models_file(models_file or MODELS_FILE).get("game") or {})
    known = set(GameSettings.__dataclass_fields__)
    unknown = sorted(set(table) - known)
    if unknown:
        raise RuntimeError(
            f"models.toml [game]: unknown setting(s) {', '.join(unknown)}; known: {', '.join(sorted(known))}"
        )
    for key, value in table.items():
        if not isinstance(value, int) or isinstance(value, bool) or value < 0:
            raise RuntimeError(
                f"models.toml [game]: {key} must be a whole number >= 0, got {value!r}"
            )
    settings = GameSettings(**table)
    if (
        settings.actor_recent_events < 1
        or not 1 <= settings.actor_event_chunk <= settings.actor_recent_events
    ):
        raise RuntimeError(
            "models.toml [game]: need actor_recent_events >= 1 and 1 <= actor_event_chunk <= actor_recent_events"
        )
    return settings


@dataclass(frozen=True)
class NlpSettings:
    """Optional local-model checks from ``models.toml [nlp]`` (need ``uv sync --extra nlp``; all off by default).

    See docs/experiments/classic-nlp-offline.md (offline) and 0.3.1-nlp-long-games.md (live A/B): ``memory`` paid off
    clearly; ``names``, ``agency`` and ``moments`` did not, and stay experimental.
    """

    memory: bool = (
        False  # actors: the recent events, plus older ones retrieved by similarity (same budget)
    )
    names: bool = (
        False  # the player's coined names: NER in addition to the capitalised-word heuristic
    )
    agency: bool = (
        False  # editor suspects: a dependency-parse rule in addition to the verb keywords
    )
    moments: bool = (
        False  # editor hints: beat-sheet moments an NLI model finds missing from the prose
    )
    memory_recent: int = (
        30  # of the [game] budget, this many most recent events (chunked); the rest is retrieved
    )
    memory_chunk: int = 10
    embed_model: str = "Qwen/Qwen3-Embedding-0.6B"
    ner_model: str = "en_core_web_trf"
    nli_model: str = "dleemiller/finecat-nli-v2-m"
    nli_int8: bool = True  # dynamic INT8 on CPU: ~3x faster, same accuracy (offline benchmark)
    moment_threshold: float = (
        0.8  # "missing" score (1 - entailment) above which a moment is reported
    )
    threads: int = 0  # torch CPU threads (0: torch's default)

    @property
    def enabled(self) -> bool:
        return self.memory or self.names or self.agency or self.moments


def load_nlp_settings(models_file: Path | None = None) -> NlpSettings:
    table = dict(_models_file(models_file or MODELS_FILE).get("nlp") or {})
    fields = NlpSettings.__dataclass_fields__
    unknown = sorted(set(table) - set(fields))
    if unknown:
        raise RuntimeError(
            f"models.toml [nlp]: unknown setting(s) {', '.join(unknown)}; known: {', '.join(sorted(fields))}"
        )
    defaults = NlpSettings()
    for key, value in table.items():
        want = type(getattr(defaults, key))
        ok = isinstance(value, want) and (want is bool or not isinstance(value, bool))
        if want is float and isinstance(value, int) and not isinstance(value, bool):
            ok, table[key] = True, float(value)
        if not ok:
            raise RuntimeError(f"models.toml [nlp]: {key} must be a {want.__name__}, got {value!r}")
        if want is int and value < 0:
            raise RuntimeError(f"models.toml [nlp]: {key} must be >= 0, got {value!r}")
    settings = NlpSettings(**table)
    if settings.memory_chunk < 1 or not 0.0 <= settings.moment_threshold <= 1.0:
        raise RuntimeError(
            "models.toml [nlp]: need memory_chunk >= 1 and 0 <= moment_threshold <= 1"
        )
    return settings


_nlp_settings: NlpSettings | None = None


def nlp_settings() -> NlpSettings:
    """The [nlp] settings, read once per process."""
    global _nlp_settings  # noqa: PLW0603 - deliberate process-wide lazy cache
    if _nlp_settings is None:
        _nlp_settings = load_nlp_settings()
    return _nlp_settings


_game_settings: GameSettings | None = None


def game_settings() -> GameSettings:
    """The [game] settings, read once per process (like the model config: restart to apply changes)."""
    global _game_settings  # noqa: PLW0603 - deliberate process-wide lazy cache
    if _game_settings is None:
        _game_settings = load_game_settings()
    return _game_settings
