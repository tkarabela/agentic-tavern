"""Settings: ``tavern.toml`` is their one source (``tavern.example.toml`` documents every key).

Sections:

- ``[models.<alias>]`` a model defined once by name (endpoint, model name, key, and any default setting), which
  ``[planner]``, ``[writer]`` and each of their stages pick with ``use = "<alias>"`` (TASK-008).
- ``[planner]`` the rational model: ingestion and every JSON / decision role in the game loop (required).
- ``[writer]``  the artistic model that writes the story prose as plain text (optional: else the planner writes).
- ``[game]``    engine knobs; ``[memory]`` what an actor remembers (recall, consolidation); ``[facts]`` the fact
  store; ``[server]`` where ``agentic-tavern`` listens. ``[nlp]`` is read for its old keys (TASK-079).

Environment variables say where things are: ``TAVERN_DATA_DIR`` (the user's data: ``tavern.toml``, ``cards/``,
``players/``, ``games/``, ``runs/``, ``cache/``; TASK-104.5: the one folder that must be writable and kept),
``TAVERN_CONFIG`` (the settings file, default ``<data>/tavern.toml``), each data folder on its own
(``TAVERN_CARDS_DIR``, ``TAVERN_PLAYERS_DIR``, ``TAVERN_GAMES_DIR``, ``TAVERN_RUNS_DIR``, ``TAVERN_CACHE_DIR``),
``TAVERN_DEFAULTS_DIR`` (the shipped cards and players) and ``TAVERN_FRONTEND_DIR``. ``TAVERN_HOST`` and
``TAVERN_PORT`` go over ``[server]`` (TASK-104.5, for a container). A model's key can come from an env var that
``api_key_env`` names.
"""

import dataclasses
import logging
import os
import tomllib
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Mapping

CONFIG_NAME = "tavern.toml"
log = logging.getLogger(__name__)
GAME_MODES = ("staged", "chat")  # TASK-047: ``game.enums.GameMode``
PLAY_LAYER_LEVELS = ("full", "secrets", "off")  # TASK-092: ``[game] play_layer``
_PACKAGE = Path(__file__).resolve().parent
_SOURCE = _PACKAGE.parents[1]  # the checkout, when running from one


class SettingsError(RuntimeError):
    """``tavern.toml`` is invalid, or names no usable planner."""


def _root(source: Path) -> Path:
    """Where the data folders and tavern.toml live by default: next to the code in a source checkout, in the
    directory the server is started from when the package is installed."""
    return source if (source / "pyproject.toml").exists() else Path.cwd()


def _defaults(package: Path, source: Path) -> Path:
    """The shipped cards and players: inside an installed package (see hatch_build.py), else ``default/``."""
    packaged = package / "default"
    return packaged if packaged.is_dir() else source / "default"


def _frontend(package: Path, source: Path) -> Path:
    """The built GUI: inside an installed package (see hatch_build.py), else ``frontend/dist`` of the checkout."""
    packaged = package / "frontend"
    return packaged if (packaged / "index.html").exists() else source / "frontend" / "dist"


PROJECT_ROOT = _root(_SOURCE)


@dataclass(frozen=True)
class Paths:
    """Where the settings file, the cards and the saved data live."""

    config: Path  # tavern.toml
    cards: Path  # character cards
    runs: Path  # ingestion runs
    cache: Path  # player-independent ingestion stages, NLP embeddings
    games: Path
    players: Path  # saved player identities
    defaults: (
        Path  # the cards and players that ship with the program, copied into a new data folder
    )
    frontend: Path  # the built Vue GUI, served at /

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None, root: Path | None = None) -> Paths:
        env = os.environ if env is None else env
        root = root or PROJECT_ROOT

        def where(name: str, default: Path) -> Path:
            return Path(env[name]) if env.get(name) else default

        data = where("TAVERN_DATA_DIR", root / "data")
        config = where("TAVERN_CONFIG", data / CONFIG_NAME)
        if env is os.environ and not env.get("TAVERN_CONFIG"):
            move_old_config(root / CONFIG_NAME, config)
        return cls(
            config=config,
            cards=where("TAVERN_CARDS_DIR", data / "cards"),
            runs=where("TAVERN_RUNS_DIR", data / "runs"),
            cache=where("TAVERN_CACHE_DIR", data / "cache"),
            games=where("TAVERN_GAMES_DIR", data / "games"),
            players=where("TAVERN_PLAYERS_DIR", data / "players"),
            defaults=where("TAVERN_DEFAULTS_DIR", _defaults(_PACKAGE, _SOURCE)),
            frontend=where("TAVERN_FRONTEND_DIR", _frontend(_PACKAGE, _SOURCE)),
        )

    @classmethod
    def under(cls, root: Path) -> Paths:
        """Everything in one folder (tests, scratch copies), the shipped defaults included (``root/default``)."""
        return replace(cls.from_env({}, root), defaults=root / "default")


def move_old_config(old: Path, new: Path) -> bool:
    """TASK-104.5: ``tavern.toml`` lived beside the data folder before; move it into it once (when the new place has
    none), so the data folder is all a server keeps. Whether it moved. A relative ``[chat] preset`` it names is
    resolved from the file's folder, which changes: a warning names one that is no longer found."""
    if new.exists() or not old.is_file():
        return False
    try:
        new.parent.mkdir(parents=True, exist_ok=True)
        old.replace(new)
    except OSError as exc:
        log.warning("could not move %s to %s (%s); it is not read from there", old, new, exc)
        return False
    log.warning("moved %s to %s: the settings now live in the data folder (TASK-104.5)", old, new)
    try:
        preset = (_read(new).get("chat") or {}).get("preset") or ""
    except SettingsError:
        return True
    relative = isinstance(preset, str) and preset and not Path(preset).expanduser().is_absolute()
    if relative and not (new.parent / preset).exists() and (old.parent / preset).exists():
        log.warning(
            "%s [chat] preset = %r is read from %s now: move the preset there, or give its full path",
            CONFIG_NAME,
            preset,
            new.parent,
        )
    return True


# --- models -----------------------------------------------------------------------------------------------------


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
        None  # seconds without data before a request fails; None = llm.client.TIMEOUT_S (240)
    )
    context: int | None = (
        None  # the server's context size in tokens; None = ask the server (llm/context.py)
    )
    # structured answers: "json_object" (any OpenAI-compatible server) or "json_schema" (decoding constrained to the
    # stage's schema; llama.cpp, vLLM: always parseable and complete, no quality gain - E1, for local planners)
    response_format: str = "json_object"
    # Per-stage overrides, e.g. {"interpreter": {"extra": {"reasoning": {"effort": "low"}}, "temperature": 0.2}}.
    # Keys are LLM stage names (interpreter, director, actor, adjudicator, continuity, ...); "extra" is deep-merged.
    roles: dict = field(default_factory=dict)
    alias: str = ""  # the [models.<alias>] it came from; "" for an endpoint written in [planner] / [writer] itself
    # Stages that run on another model (``use`` in their role table, TASK-008): stage -> that model's config, whose
    # ``roles`` hold the overrides of every stage routed to it. Stages that share an alias share one config.
    routes: dict = field(default_factory=dict)
    # TASK-103: the kind of backend (PROVIDERS). It sets the default endpoint and key variable, the protocol
    # (Anthropic Messages for "anthropic", OpenAI chat completions for the rest) and how ``thinking`` is sent.
    provider: str = "openai-compatible"
    # TASK-103: how much the model thinks (THINKING_LEVELS); None sends nothing (the provider's default). A stage's
    # ``thinking`` in its role table goes over this one; ``llm.thinking`` translates it for the provider.
    thinking: str | None = None
    # TASK-103: a level renamed for a model with its own names, e.g. {"high": "xhigh"} for Qwen3.8's template
    thinking_levels: dict = field(default_factory=dict)
    # TASK-103: the server behind an "openai-compatible" endpoint (SERVERS), for how ``thinking`` is sent; "" asks
    # the server when the context is detected (``llm.context.probe_server``)
    server: str = ""


_LLM_KEYS = {
    "base_url",
    "api_key",
    "api_key_env",
    "model",
    "temperature",
    "max_tokens",
    "stop",
    "extra",
    "timeout",
    "context",
    "response_format",
    "roles",
    "provider",
    "thinking",
    "thinking_levels",
    "server",
}
RESPONSE_FORMATS = ("json_object", "json_schema")
ENDPOINT_KEYS = (
    "base_url",
    "api_key",
    "api_key_env",
    "model",
    "provider",
)  # what names a model: an alias holds them
_ALIAS_KEYS = _LLM_KEYS - {"roles"}
_SECTION_KEYS = _LLM_KEYS | {"use"}

# TASK-103: the backend kinds, each with its default endpoint and the env var its key is read from by default
OPENAI_COMPATIBLE = "openai-compatible"
ANTHROPIC = "anthropic"
OPENROUTER = "openrouter"
OPENCODE_GO = "opencode-go"
PROVIDERS: dict[str, tuple[str, str]] = {
    OPENAI_COMPATIBLE: ("", ""),
    OPENROUTER: ("https://openrouter.ai/api/v1", "OPENROUTER_API_KEY"),
    # its chat-completions base, as its model list gives it (``api.chat-completions.base_url``)
    OPENCODE_GO: ("https://opencode.ai/inference/go/openai/v1", "OPENCODE_API_KEY"),
    ANTHROPIC: ("https://api.anthropic.com", "ANTHROPIC_API_KEY"),
}
# TASK-103: ``thinking``: "off", or an effort from the least to the most (each provider takes the nearest it has)
THINKING_LEVELS = ("off", "minimal", "low", "medium", "high", "xhigh", "max")
# TASK-103: the servers an "openai-compatible" endpoint can be, for how ``thinking`` is sent ("openai": any other)
SERVERS = ("llama.cpp", "vllm", "koboldcpp", "litellm", "openai")


def _normalize_url(url: str, provider: str = OPENAI_COMPATIBLE) -> str:
    url = url.rstrip("/")
    if provider == ANTHROPIC:  # the Anthropic SDK adds /v1 to its paths itself
        return url.removesuffix("/v1")
    return url if url.endswith("/v1") else url + "/v1"


def _provider(section: dict, name: str) -> str:
    value = section.get("provider", OPENAI_COMPATIBLE)
    if value not in PROVIDERS:
        raise SettingsError(
            f"{CONFIG_NAME} [{name}]: provider must be one of {', '.join(PROVIDERS)}, got {value!r}"
        )
    return value


def _thinking(value: object, name: str) -> str | None:
    if value is None or (isinstance(value, str) and value in THINKING_LEVELS):
        return value
    raise SettingsError(
        f"{CONFIG_NAME} [{name}]: thinking must be one of {', '.join(THINKING_LEVELS)}, got {value!r}"
    )


def _thinking_levels(section: dict, name: str) -> dict:
    value = section.get("thinking_levels") or {}
    bad = (
        [value]
        if not isinstance(value, dict)
        else [k for k, v in value.items() if k not in THINKING_LEVELS or not isinstance(v, str)]
    )
    if bad:
        raise SettingsError(
            f"{CONFIG_NAME} [{name}]: thinking_levels maps a level ({', '.join(THINKING_LEVELS)}) to the name the "
            f'model takes, e.g. {{ high = "xhigh" }}; got {value!r}'
        )
    return dict(value)


def _server(section: dict, name: str) -> str:
    value = section.get("server", "")
    if value and value not in SERVERS:
        raise SettingsError(
            f"{CONFIG_NAME} [{name}]: server must be one of {', '.join(SERVERS)}, got {value!r}"
        )
    return value


def _timeout(section: dict, name: str) -> float | None:
    """A section's timeout applies to its own endpoint or to the planner's it falls back to (like its roles)."""
    value = section.get("timeout")
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int | float) or value <= 0:
        raise SettingsError(
            f"{CONFIG_NAME} [{name}]: timeout must be a number of seconds > 0, got {value!r}"
        )
    return float(value)


def _context(section: dict, name: str) -> int | None:
    """``context = N`` overrides what the server reports (or stands in when it reports nothing), like timeout."""
    value = section.get("context")
    if value is None:
        return None
    if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
        raise SettingsError(
            f"{CONFIG_NAME} [{name}]: context must be a whole number of tokens > 0, got {value!r}"
        )
    return value


def _response_format(section: dict, name: str) -> str:
    value = section.get("response_format", "json_object")
    if value not in RESPONSE_FORMATS:
        raise SettingsError(
            f"{CONFIG_NAME} [{name}]: response_format must be one of {', '.join(RESPONSE_FORMATS)}, got {value!r}"
        )
    return value


def _merge(base: dict, override: dict) -> dict:
    """``override`` over ``base``; nested tables (``extra``) are merged key by key."""
    out = dict(base)
    for k, v in override.items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def _aliases(table: dict) -> dict[str, dict]:
    """``[models.<alias>]``: each a model's endpoint and name (both required), its key, and default settings."""
    models = table.get("models") or {}
    if not isinstance(models, dict):
        raise SettingsError(f"{CONFIG_NAME} [models]: expected tables [models.<alias>]")
    for name, alias in models.items():
        where = f"{CONFIG_NAME} [models.{name}]"
        if not isinstance(alias, dict):
            raise SettingsError(f"{where}: expected a table with base_url and model")
        unknown = sorted(set(alias) - _ALIAS_KEYS)
        if unknown:
            hint = " (a stage's settings go in [planner.roles.<stage>] / [writer.roles.<stage>])"
            raise SettingsError(
                f"{where}: unknown setting(s) {', '.join(unknown)}; known: {', '.join(sorted(_ALIAS_KEYS))}"
                + (hint if "roles" in unknown else "")
            )
        provider = _provider(alias, f"models.{name}")
        if not alias.get("model"):
            raise SettingsError(f"{where}: needs model")
        if not (alias.get("base_url") or PROVIDERS[provider][0]):
            raise SettingsError(
                f'{where}: needs base_url (or a provider with its own endpoint: provider = "{ANTHROPIC}", '
                f'"{OPENROUTER}" or "{OPENCODE_GO}")'
            )
    return models


def _use(section: dict, where: str, aliases: dict[str, dict]) -> tuple[dict, str]:
    """``section`` over the alias its ``use`` names, and that alias ("" and ``section`` itself without ``use``)."""
    if "use" not in section:
        return section, ""
    name = section["use"]
    if name not in aliases:
        known = ", ".join(sorted(aliases)) or "none defined"
        raise SettingsError(
            f"{CONFIG_NAME} [{where}]: use = {name!r} names no [models.{name}] (known: {known})"
        )
    clash = [k for k in ENDPOINT_KEYS if k in section]
    if clash:
        raise SettingsError(
            f"{CONFIG_NAME} [{where}]: {', '.join(clash)} beside use = {name!r}: a model's endpoint, name and key "
            f"belong in [models.{name}]"
        )
    rest = {k: v for k, v in section.items() if k not in ("use", "roles")}
    return _merge(aliases[name], rest), name


def _config(section: dict, role: str, where: str, alias: str) -> LLMConfig | None:
    """The endpoint ``section`` (expanded by ``_use``) names; None without ``model`` and an endpoint (``base_url``,
    or the provider's own). The key: ``api_key``, else the env var ``api_key_env`` names, else the provider's."""
    provider = _provider(section, where)
    default_url, default_env = PROVIDERS[provider]
    base_url, model = section.get("base_url") or default_url, section.get("model")
    if not (base_url and model):
        return None
    key_env = section.get("api_key_env") or default_env
    api_key = section.get("api_key") or (os.environ.get(key_env, "") if key_env else "")
    if (
        not api_key and provider != OPENAI_COMPATIBLE
    ):  # a hosted provider refuses every call without one
        raise SettingsError(
            f"{CONFIG_NAME} [{f'models.{alias}' if alias else where}]: no key for provider {provider!r}: set the "
            f"env var {key_env}, or give "
            'api_key_env = "<another env var>" or api_key = "..."'
        )
    thinking = _thinking(section.get("thinking"), where)
    return LLMConfig(
        base_url=_normalize_url(base_url, provider),
        api_key=api_key or "none",  # local servers usually accept anything
        model=model,
        role=role,
        source=f"{CONFIG_NAME} [models.{alias}]" if alias else CONFIG_NAME,
        temperature=section.get("temperature"),
        max_tokens=section.get("max_tokens"),
        stop=tuple(section.get("stop") or ()),
        extra=dict(section.get("extra") or {}),
        timeout=_timeout(section, where),
        context=_context(section, where),
        response_format=_response_format(section, where),
        alias=alias,
        provider=provider,
        thinking=thinking,
        thinking_levels=_thinking_levels(section, where),
        server=_server(section, where),
    )


def _roles(section: dict, role: str, own: str, aliases: dict[str, dict]) -> tuple[dict, dict]:
    """``[<role>.roles]``: the overrides of the stages on the section's own model, and the routes of the stages
    whose ``use`` names another model (stage -> that model's config). A routed stage takes its alias's settings,
    then its own table's; the section's own settings are for the section's model and do not reach it."""
    roles: dict = {}
    routed: dict[str, dict] = {}  # alias -> stage -> its overrides
    for stage, table in (section.get("roles") or {}).items():
        where = f"{role}.roles.{stage}"
        inline = [k for k in ENDPOINT_KEYS if k in table]
        if inline:
            raise SettingsError(
                f"{CONFIG_NAME} [{where}]: {', '.join(inline)}: a stage picks another model with "
                'use = "<alias>", and the model is defined in [models.<alias>]'
            )
        _thinking(table.get("thinking"), where)
        overrides = {k: v for k, v in table.items() if k != "use"}
        if "use" not in table or table["use"] == own:
            roles[stage] = overrides
            continue
        _use(table, where, aliases)  # the alias exists
        routed.setdefault(table["use"], {})[stage] = overrides
    routes: dict = {}
    for name, stages in routed.items():
        cfg = _config(aliases[name], role, f"models.{name}", name)
        if cfg is None:  # not reached: _aliases requires a model and an endpoint
            continue
        cfg = replace(cfg, roles=stages)
        for stage in stages:
            routes[stage] = cfg
    return roles, routes


def _llm(section: dict, role: str, aliases: dict[str, dict] | None = None) -> LLMConfig | None:
    """The model a ``[planner]`` / ``[writer]`` section names, by ``use`` or inline; None without one."""
    aliases = aliases or {}
    unknown = sorted(set(section) - _SECTION_KEYS)
    if unknown:
        raise SettingsError(
            f"{CONFIG_NAME} [{role}]: unknown setting(s) {', '.join(unknown)}; "
            f"known: {', '.join(sorted(_SECTION_KEYS))}"
        )
    expanded, alias = _use(section, role, aliases)
    cfg = _config(expanded, role, role, alias)
    if cfg is None:
        return None
    roles, routes = _roles(section, role, alias, aliases)
    return replace(cfg, roles=roles, routes=routes)


def _writer(
    section: dict, planner: LLMConfig | None, aliases: dict[str, dict] | None = None
) -> LLMConfig | None:
    """The ``[writer]`` model, else the planner (keeping its timeout, context and thinking unless ``[writer]`` sets
    them; ``[writer.roles]`` apply either way, and route their stages as the planner's do)."""
    aliases = aliases or {}
    own = _llm(section, "writer", aliases)
    timeout, context = (
        _timeout(section, "writer"),
        _context(section, "writer"),
    )  # checked either way
    thinking = _thinking(section.get("thinking"), "writer")
    if own is not None or planner is None:
        return own
    roles, routes = _roles(section, "writer", planner.alias, aliases)
    return replace(
        planner,
        role="writer",
        source=f"planner fallback ({planner.source})",
        roles=roles,
        routes={stage: replace(cfg, role="writer") for stage, cfg in routes.items()},
        timeout=timeout or planner.timeout,
        context=context or planner.context,
        thinking=thinking or planner.thinking,
    )


# --- engine, memory, server --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class GameSettings:
    """Engine knobs from ``[game]`` (see tavern.example.toml for what they cost in context)."""

    actor_recent_events: int = (
        80  # an actor sees at most this many of the most recent events it knows ...
    )
    actor_event_chunk: int = (
        20  # ... older ones are dropped this many at a time (keeps the prompt prefix cacheable) ...
    )
    actor_own_events: int = 20  # ... plus this many dropped events it took part in itself
    continuity_check: bool = (
        True  # the planner checks each writer draft against what was decided (design doc §11.1)
    )
    # TASK-060: an accepted event the player was there for that the final prose does not show (the continuity check
    # names it) leaves the ledger and every character's knowledge; false keeps it (the check's list is still recorded)
    strike_unshown_events: bool = True
    # undo snapshots kept for this many latest turns (0: all); those of scene and chapter starts stay for good
    # (a stopgap while games are JSON files: revisit once storage moves to rows / SQLite, so forks reach any turn)
    undo_turns: int = 10
    # TASK-084: while the record lane of the turn before still runs, the next turn's interpreter and director calls
    # are made ahead on a copy of the game; the real turn takes an answer only for the same request (llm/speculation)
    calls_ahead: bool = True
    # a chapter's turn budget (0: none): the director sees it and is called when the arc falls behind it, and at
    # twice the budget the chapter goes to its finale (devel/docs/experiments/0.4.x-chapter-pacing.md)
    chapter_turns: int = 20
    # prompt budgets in tokens (game/budget.py): over it, the oldest parts of a prompt's trimmable sections give way.
    # 0: the model's context less the answer's max_tokens (and a retry's reserve), or none if the context is unknown;
    # < 0: no budget. Planner: the actor, director and adjudicator prompts; writer: its history of earlier turns.
    planner_prompt_tokens: int = 0
    writer_prompt_tokens: int = 0
    # the finale's answer is read in a small planner call of its own before the adjudicator (0.4.x finale run 6);
    # false: the adjudicator labels it alone. Off for a local 30B planner, on which the read and the director's
    # staging are not yet in step (devel EXP-032: 3 of 6 Gemma 4 31B finales ended on the player's answer)
    finale_answer_read: bool = True
    # TASK-047: the mode a new game is played in unless it is created with one: "staged" (the turn's stages) or
    # "chat" (the raw chat and one writer call, ``[chat]``)
    mode: str = "staged"
    # TASK-092: what the play-layer call marks at each chapter's close: "full" (the card's secrets now out and goals
    # now over), "secrets" (its goal marks dropped: on Gemma 4 31B its goal marks were often wrong, its secret marks
    # not), or "off" (no call; marks made earlier stay in the game)
    play_layer: str = "full"

    def __post_init__(self) -> None:
        if self.mode not in GAME_MODES:
            msg = f"mode must be one of {', '.join(GAME_MODES)}, got {self.mode!r}"
            raise ValueError(msg)
        if self.play_layer not in PLAY_LAYER_LEVELS:
            msg = (
                f"play_layer must be one of {', '.join(PLAY_LAYER_LEVELS)}, got {self.play_layer!r}"
            )
            raise ValueError(msg)
        if self.chapter_turns < 0:
            msg = "need chapter_turns >= 0"
            raise ValueError(msg)
        if (
            self.actor_recent_events < 1
            or not 1 <= self.actor_event_chunk <= self.actor_recent_events
        ):
            msg = "need actor_recent_events >= 1 and 1 <= actor_event_chunk <= actor_recent_events"
            raise ValueError(msg)


@dataclass(frozen=True)
class ChatSettings:
    """``[chat]``: the chat mode's request (TASK-047)."""

    # a SillyTavern chat-completion preset file (relative to tavern.toml's folder); "" the engine's own plain one
    preset: str = ""
    # the cap on the request in tokens (estimated): over it the chat's oldest exchanges are left out, so many at a
    # time that the request falls cut_tokens under the cap; 0: no cap. The chat itself is never cut
    prompt_tokens: int = 32000
    cut_tokens: int = 8000
    # the reply's max_tokens; 0: the preset's (SillyTavern's openai_max_tokens)
    max_tokens: int = 0
    # TASK-048: the book. Off: the request is the plain one. On: after each reply the keeper (a [planner] call, stage
    # "keeper") keeps entries on the people, places and things of the chat; the chapter's core (the entries most
    # present in the history kept, chosen at each cut and frozen until the next) goes in the World Info (before)
    # marker, and the other entries in the scene or named go in at book_depth
    book: bool = False
    book_core_tokens: int = 1500  # the core block's budget (estimated tokens)
    book_tokens: int = 1200  # the depth block's budget
    book_depth: int = 3
    keeper_timeout_s: float = 60.0  # past it the turn ends with the book as it was
    keeper_turns: int = 3  # the most exchanges one keeper call reads (after a failed one)
    keeper_every: int = (
        1  # the keeper runs after every n-th reply, and reads the exchanges since the last
    )
    keeper_context: int = 1  # the exchanges before the passage the keeper is shown as already kept

    def __post_init__(self) -> None:
        if self.prompt_tokens and self.cut_tokens >= self.prompt_tokens:
            msg = "need cut_tokens < prompt_tokens"
            raise ValueError(msg)

    def preset_path(self, config: Path) -> Path | None:
        """The preset's file, or None for the engine's own."""
        if not self.preset:
            return None
        path = Path(self.preset).expanduser()
        return path if path.is_absolute() else config.parent / path


MEMORY_RECALLS = ("recent", "similarity")


@dataclass(frozen=True)
class MemorySettings:
    """``[memory]``: what an actor remembers of the story (TASK-079 gathered it here). Two mechanisms, recall on by
    default (TASK-009) and consolidation off; the fact store is ``[facts]``.

    - **Recall** (``recall``; before TASK-079 ``[nlp] memory``): which of the actor's older raw events fill its event
      budget (``[game]``). ``"recent"``: the most recent ones, the cap alone. ``"similarity"``: the ``recall_recent``
      most recent (dropped ``recall_chunk`` at a time) and the older ones most similar to the beat, ranked by
      ``embed_model`` on the CPU (onnxruntime; no LLM call), in the actor's section OLDER EVENTS YOU NOW RECALL. It
      writes nothing. ``agentic-tavern`` downloads the model at its start when it is not there yet; a model that
      cannot be loaded later leaves the cap alone.
    - **Consolidation** (``consolidation``, TASK-055): at a scene's close the record lane writes one to five memories
      for each character who witnessed it (a planner call each, stage ``consolidate``), shown in WHAT YOU REMEMBER OF
      EARLIER SCENES in place of raw events by size (TASK-082). Off, no call is made and every prompt is as without it.

    ``embed_model`` (one with a pinned ONNX export, ``nlp.EXPORTS``) and ``embed_threads`` (onnxruntime's CPU threads;
    0: its default) serve recall and ``[facts] asked = "similarity"`` alike.
    """

    recall: str = "similarity"
    recall_recent: int = (
        30  # of the [game] budget, this many most recent events (chunked); the rest is recalled
    )
    recall_chunk: int = 10
    consolidation: bool = False
    embed_model: str = "Qwen/Qwen3-Embedding-0.6B"
    embed_threads: int = 0

    def __post_init__(self) -> None:
        if self.recall not in MEMORY_RECALLS:
            msg = f"recall must be one of {', '.join(MEMORY_RECALLS)}, got {self.recall!r}"
            raise ValueError(msg)
        if self.recall_chunk < 1:
            msg = "need recall_chunk >= 1"
            raise ValueError(msg)
        from .nlp import EXPORTS  # noqa: PLC0415 - nlp reads these settings

        if self.embed_model not in EXPORTS:
            msg = f"embed_model must be one of {', '.join(EXPORTS)} (a model with an ONNX export), got {self.embed_model!r}"
            raise ValueError(msg)

    @property
    def recalls(self) -> bool:
        """Recall by similarity is on."""
        return self.recall == "similarity"


# TASK-079: the [nlp] keys that moved to [memory], and those of the checks that were removed
NLP_MOVED = {
    "memory": "recall",
    "memory_recent": "recall_recent",
    "memory_chunk": "recall_chunk",
    "embed_model": "embed_model",
    "threads": "embed_threads",
}
NLP_REMOVED = frozenset(
    {"names", "agency", "moments", "ner_model", "nli_model", "nli_int8", "moment_threshold"}
)
_noted: set[str] = set()  # the old keys the log has noted, once each per process


def _note_once(key: str, message: str) -> None:
    if key not in _noted:
        _noted.add(key)
        log.warning("%s %s", CONFIG_NAME, message)


def _memory_table(table: dict) -> dict[str, Any]:
    """``[memory]`` with the old ``[nlp]`` keys mapped in (TASK-079, ``NLP_MOVED``): ``[nlp] memory = true`` is
    ``recall = "similarity"``, false is ``"recent"``. An old key whose new key is set too is an error that names both;
    a removed check's key is noted in the log and ignored."""
    memory = dict(table.get("memory") or {})
    old = dict(table.get("nlp") or {})
    unknown = sorted(set(old) - set(NLP_MOVED) - NLP_REMOVED)
    if unknown:
        raise SettingsError(
            f"{CONFIG_NAME} [nlp]: unknown setting(s) {', '.join(unknown)}; the section's settings moved to "
            "[memory] (TASK-079): " + ", ".join(f"{k} is {v}" for k, v in NLP_MOVED.items())
        )
    defaults = MemorySettings()
    for key, value in old.items():
        if key in NLP_REMOVED:
            _note_once(
                f"nlp.{key}",
                f"[nlp] {key}: that check was removed (TASK-079); the setting is ignored",
            )
            continue
        new = NLP_MOVED[key]
        if new in memory:
            raise SettingsError(
                f"{CONFIG_NAME}: [nlp] {key} and [memory] {new} are the same setting; keep [memory] {new}"
            )
        want = bool if key == "memory" else type(getattr(defaults, new))
        if not isinstance(value, want) or (want is not bool and isinstance(value, bool)):
            raise SettingsError(
                f"{CONFIG_NAME} [nlp]: {key} must be a {want.__name__}, got {value!r}"
            )
        memory[new] = ("similarity" if value else "recent") if key == "memory" else value
        _note_once(
            f"nlp.{key}", f"[nlp] {key} is now [memory] {new} (TASK-079); the old key still loads"
        )
    return memory


FACT_CADENCES = ("turn", "scene")
FACT_ROLES = ("actor",)
FACT_ASKED = ("words", "similarity")
FACT_CLOSES = ("scene", "off")


@dataclass(frozen=True)
class FactsSettings:
    """``[facts]`` (TASK-056): the fact store. On, the record lane's chronicler (a planner call, stage ``chronicler``)
    reads the accepted events of each turn (``cadence = "turn"``) or of each closed scene (``"scene"``, one call at
    its close: for a slow local model) and writes the lasting facts they establish; code checks them, supersedes the
    old versions and derives who holds each. Off (the default), no call is made.

    ``prompts`` (TASK-067): the roles whose prompts read the facts; ``actor`` is the one role so far. Empty (the
    default), no prompt changes; a role listed needs ``enabled``.

    ``asked`` (TASK-070): what brings into an actor's block a fact the turn asks about whose subject is not here:
    ``"words"`` (the default), two content words shared with what the actor perceived; ``"similarity"``, the
    [memory] embedding model (``embed_model``, on the CPU) ranks the facts against the turn, the words standing in when
    the model cannot be used.

    ``close`` (TASK-072): closing a fact that has ended without an event that says so (a plan carried out, a
    deadline passed, a thing given back). ``"scene"`` (the default): at each scene's close one more call (stage
    ``chronicler``) lists the open facts about the scene's people, places and things that can end and asks which the
    scene's events show ended; an ending of the kinds it often gets wrong goes to a second call that asks whether the
    fact still stands, and is closed only if not; and an end the chronicler gives per turn closes only the fact its
    value names. ``"off"``: as before it.

    ``in_place_of_recalled`` (TASK-082): an actor's WHAT YOU HOLD takes the place of its recalled events
    (``[memory] recall``) by size, the oldest giving way first, so the block adds nothing to the prompt; the room is
    taken before the block's facts are chosen, so a fact whose event gave way can be shown (TASK-086). Off (the
    default), the block sits beside them: EXP-103.F5 found the recalled events carried more of the asked facts than
    the block in their place."""

    enabled: bool = False
    cadence: str = "turn"
    prompts: tuple[str, ...] = ()
    asked: str = "words"
    close: str = "scene"
    in_place_of_recalled: bool = False

    def __post_init__(self) -> None:
        if self.cadence not in FACT_CADENCES:
            msg = f"cadence must be one of {', '.join(FACT_CADENCES)}, got {self.cadence!r}"
            raise ValueError(msg)
        if self.asked not in FACT_ASKED:
            msg = f"asked must be one of {', '.join(FACT_ASKED)}, got {self.asked!r}"
            raise ValueError(msg)
        if self.close not in FACT_CLOSES:
            msg = f"close must be one of {', '.join(FACT_CLOSES)}, got {self.close!r}"
            raise ValueError(msg)
        unknown = [r for r in self.prompts if r not in FACT_ROLES]
        if unknown:
            msg = f"prompts: unknown role(s) {', '.join(map(repr, unknown))}; known: {', '.join(FACT_ROLES)}"
            raise ValueError(msg)
        if self.prompts and not self.enabled:
            msg = "prompts lists roles but enabled is false: the prompts read the facts the store writes"
            raise ValueError(msg)


@dataclass(frozen=True)
class ServerSettings:
    """``[server]``: where ``agentic-tavern`` listens (read at startup)."""

    host: str = "127.0.0.1"
    port: int = 8000

    def __post_init__(self) -> None:
        if not 1 <= self.port <= 65535:  # noqa: PLR2004 - the TCP port range
            msg = f"port must be between 1 and 65535, got {self.port}"
            raise ValueError(msg)


def _section[T](table: dict, name: str, cls: type[T]) -> T:
    """``[name]`` as a ``cls``: known keys only, each of its default's type (an int passes for a float), ints >= 0."""
    values = dict(table.get(name) or {})
    fields = {f.name: f for f in dataclasses.fields(cls)}  # pyrefly: ignore[bad-argument-type] - cls is a dataclass
    unknown = sorted(set(values) - set(fields))
    if unknown:
        raise SettingsError(
            f"{CONFIG_NAME} [{name}]: unknown setting(s) {', '.join(unknown)}; known: {', '.join(sorted(fields))}"
        )
    defaults = cls()
    for key, given in values.items():
        want = type(getattr(defaults, key))
        value = given
        if want is tuple and isinstance(given, list) and all(isinstance(x, str) for x in given):
            value = values[key] = tuple(given)  # a TOML list of strings
        if want is float and isinstance(given, int) and not isinstance(given, bool):
            value = values[key] = float(given)
        if not isinstance(value, want) or (want is not bool and isinstance(value, bool)):
            raise SettingsError(
                f"{CONFIG_NAME} [{name}]: {key} must be a {want.__name__}, got {value!r}"
            )
        if want is int and value < 0:
            raise SettingsError(f"{CONFIG_NAME} [{name}]: {key} must be >= 0, got {value!r}")
    try:
        return cls(**values)
    except ValueError as exc:
        raise SettingsError(f"{CONFIG_NAME} [{name}]: {exc}") from exc


# --- all of it --------------------------------------------------------------------------------------------------

_SECTIONS = ("models", "planner", "writer", "game", "chat", "nlp", "memory", "facts", "server")


@dataclass(frozen=True)
class Settings:
    paths: Paths
    planner: LLMConfig | None = None  # None: tavern.toml names no planner (``models`` explains)
    writer: LLMConfig | None = None  # the planner itself without a [writer] endpoint
    game: GameSettings = field(default_factory=GameSettings)
    chat: ChatSettings = field(default_factory=ChatSettings)
    memory: MemorySettings = field(default_factory=MemorySettings)
    facts: FactsSettings = field(default_factory=FactsSettings)
    server: ServerSettings = field(default_factory=ServerSettings)

    def models(self) -> tuple[LLMConfig, LLMConfig]:
        """The planner and writer endpoints; SettingsError if no planner is configured."""
        if self.planner is None or self.writer is None:
            raise SettingsError(
                f"no planner model: add [planner] with use = an alias from [models.<alias>], or with base_url "
                f"and model, to {self.paths.config} "
                "(see tavern.example.toml)"
            )
        return self.planner, self.writer


def _read(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        with path.open("rb") as f:
            return tomllib.load(f)
    except tomllib.TOMLDecodeError as exc:
        raise SettingsError(f"{path}: {exc}") from exc


def load_settings(paths: Paths | None = None) -> Settings:
    """Read and check ``tavern.toml`` (a missing file gives the defaults, without models)."""
    paths = paths or Paths.from_env()
    table = _read(paths.config)
    unknown = sorted(set(table) - set(_SECTIONS))
    if unknown:
        raise SettingsError(
            f"{CONFIG_NAME}: unknown section(s) {', '.join(unknown)}; known: {', '.join(_SECTIONS)}"
        )
    aliases = _aliases(table)
    planner = _llm(table.get("planner") or {}, "planner", aliases)
    return Settings(
        paths=paths,
        planner=planner,
        writer=_writer(table.get("writer") or {}, planner, aliases),
        game=_section(table, "game", GameSettings),
        chat=_section(table, "chat", ChatSettings),
        memory=_section({"memory": _memory_table(table)}, "memory", MemorySettings),
        facts=_section(table, "facts", FactsSettings),
        server=_server_settings(table),
    )


def _server_settings(table: dict) -> ServerSettings:
    """``[server]``, with ``TAVERN_HOST`` and ``TAVERN_PORT`` over it (TASK-104.5)."""
    server = _section(table, "server", ServerSettings)
    host, port = os.environ.get("TAVERN_HOST"), os.environ.get("TAVERN_PORT")
    if port:
        try:
            port_number = int(port)
        except ValueError:
            raise SettingsError(f"TAVERN_PORT must be a port number, got {port!r}") from None
        try:
            server = replace(server, port=port_number)
        except ValueError as exc:
            raise SettingsError(f"TAVERN_PORT: {exc}") from exc
    if host:
        server = replace(server, host=host)
    return server


def fingerprint(path: Path) -> tuple[int, int] | None:
    """Changes whenever the file does."""
    try:
        st = path.stat()
    except OSError:
        return None
    return st.st_mtime_ns, st.st_size


class SettingsSource:
    """The current settings, read again whenever ``tavern.toml`` changes (fixed settings apply without a restart;
    ``[server]`` only at the next start). ``fixed``: always these (tests)."""

    def __init__(self, paths: Paths | None = None, *, fixed: Settings | None = None) -> None:
        self.paths = fixed.paths if fixed else paths or Paths.from_env()
        self._settings = fixed
        self._fixed = fixed is not None
        self._seen: tuple[int, int] | None = None

    def get(self) -> Settings:
        """SettingsError if the file is invalid."""
        if self._fixed and self._settings is not None:
            return self._settings
        seen = fingerprint(self.paths.config)
        if self._settings is None or seen != self._seen:
            self._settings = load_settings(self.paths)
            self._seen = seen
        return self._settings
