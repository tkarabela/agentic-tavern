"""TASK-104.5: ``tavern.toml`` as a form for the GUI's settings screen, and the form written back.

Every key the form covers has a kind, a one-line hint and its default; its value is what the file sets (None: not
set, so the default holds). Writing goes through ``tomlkit``: the file keeps its comments, its layout and every key
the form does not cover (``thinking_levels``, the old ``[nlp]`` keys). A new file is checked with ``load_settings``
before it replaces the old one. API keys never leave the server: the form says only whether one is set, and a key
left as None keeps the stored one.
"""

import dataclasses
import json
from dataclasses import replace
from typing import TYPE_CHECKING, Any, Literal

import tomlkit
from pydantic import BaseModel
from tomlkit.items import Table

from .settings import (
    CONFIG_NAME,
    FACT_ASKED,
    FACT_CADENCES,
    FACT_CLOSES,
    FACT_ROLES,
    GAME_MODES,
    MEMORY_RECALLS,
    PLAY_LAYER_LEVELS,
    PROVIDERS,
    RESPONSE_FORMATS,
    SERVERS,
    THINKING_LEVELS,
    ChatSettings,
    FactsSettings,
    GameSettings,
    MemorySettings,
    ServerSettings,
    SettingsError,
    load_settings,
)
from .storage.files import write_atomic

if TYPE_CHECKING:
    from .settings import Paths

Kind = Literal["bool", "int", "float", "str", "choice", "list", "json", "secret"]


class Field(BaseModel):
    key: str
    kind: Kind
    hint: str
    choices: list[str] = []
    default: Any = (
        None  # what holds when the file does not set it (None: nothing, or decided elsewhere)
    )
    value: Any = (
        None  # what the file sets; None: not set. A secret's is always None (``is_set`` says)
    )
    is_set: bool = False  # a secret: the file has one


class Section(BaseModel):
    name: str
    hint: str
    fields: list[Field]


class RoleRow(BaseModel):
    """One stage's table, ``[planner.roles.<stage>]``: each of ``SettingsForm.role_fields`` (None: not set)."""

    stage: str
    hint: str = ""
    values: dict[str, Any] = {}


class Endpoint(BaseModel):
    """A ``[models.<alias>]`` (``name`` the alias), or ``[planner]`` / ``[writer]`` with their stages."""

    name: str
    original: str = (
        ""  # the alias as it was read ("" for a new one): renaming it keeps its other keys
    )
    fields: list[Field]
    roles: list[RoleRow] = []


class StageInfo(BaseModel):
    stage: str
    hint: str
    role: Literal["planner", "writer"]


class SettingsForm(BaseModel):
    path: str = ""
    problem: str = ""  # why the file as it is cannot be used ("" if it can)
    sections: list[Section] = []
    models: list[Endpoint] = []
    planner: Endpoint
    writer: Endpoint
    role_fields: list[Field] = []  # the columns of a stage table
    stages: list[StageInfo] = []


# --- what the form covers ----------------------------------------------------------------------------------------

SECTION_HINTS = {
    "game": "Engine knobs: memory budgets in prompts, the checks, undo, chapter pacing, the game mode.",
    "chat": "The chat mode (a raw chat and one writer call a turn): its preset, request cap and book.",
    "memory": "What an actor remembers: recall of older events (by similarity on the CPU), consolidation.",
    "facts": "The fact store: lasting facts and who holds which version (planner calls; off by default).",
    "server": "Where agentic-tavern listens; read at start. TAVERN_HOST and TAVERN_PORT go over it.",
}

HINTS: dict[str, dict[str, str]] = {
    "game": {
        "actor_recent_events": "An actor sees at most this many of the most recent events it knows (16k: 30, 32k: "
        "80, 64k+: 200).",
        "actor_event_chunk": "Older events are dropped this many at a time, so a local server's prompt cache keeps "
        "matching.",
        "actor_own_events": "Plus this many dropped events the actor took part in itself.",
        "continuity_check": "The planner checks each writer draft against what was decided; the writer rewrites "
        "once if needed.",
        "strike_unshown_events": "Accepted events the final prose does not show leave the ledger and everyone's "
        "knowledge.",
        "undo_turns": "Undo snapshots kept for the latest turns (0: all; a 100-turn game then takes a few hundred "
        "MB).",
        "calls_ahead": "Send a new turn's first calls while the last turn's record work still runs (faster, same "
        "play).",
        "chapter_turns": "A chapter's turn budget; at twice it the chapter goes to its finale (0: no budget).",
        "planner_prompt_tokens": "Planner prompt budget in tokens (0: from the model's context; -1: none).",
        "writer_prompt_tokens": "Writer prompt budget in tokens (0: from the model's context; -1: none).",
        "finale_answer_read": "Read the finale's answer in a planner call of its own (off for a local ~30B "
        "planner).",
        "mode": "The mode a new game is played in unless chosen: staged (the turn's stages) or chat.",
        "play_layer": "At each chapter's close, mark the card's secrets now out and goals now over (full), "
        "secrets only, or off.",
    },
    "chat": {
        "preset": "A SillyTavern chat-completion preset file (relative to this file's folder); empty: the "
        "engine's own.",
        "prompt_tokens": "The cap on the request in tokens; over it the oldest exchanges are left out (0: no cap).",
        "cut_tokens": "How far under the cap a cut goes, so the request keeps its beginning until the next cut.",
        "max_tokens": "The reply's max tokens (0: the preset's).",
        "book": "Keep a book of people, places and things (a planner call after each reply).",
        "book_core_tokens": "Budget of the book's core block, sent in the World Info (before) marker.",
        "book_tokens": "Budget of the other entries in the scene or just named.",
        "book_depth": "How many messages from the end those entries go in.",
        "keeper_timeout_s": "Seconds; past it the turn ends with the book as it was.",
        "keeper_turns": "The most exchanges one keeper call reads (after a failed one).",
        "keeper_every": "The keeper runs after every n-th reply.",
        "keeper_context": "Exchanges before those read that the keeper is shown as already kept.",
    },
    "memory": {
        "recall": "recent: the most recent events only; similarity: also the older ones most like the beat "
        "(a 2.4 GB model on the CPU).",
        "recall_recent": "Of the [game] budget, this many most recent events; the rest is recalled.",
        "recall_chunk": "Recent events are dropped this many at a time.",
        "consolidation": "At a scene's close, each witness gets one to five memories of it (a planner call each).",
        "embed_model": "The embedding model for recall and [facts] asked = similarity.",
        "embed_threads": "onnxruntime CPU threads for it (0: its default).",
    },
    "facts": {
        "enabled": "Keep the fact store: after each turn (or scene) the chronicler records the lasting facts.",
        "cadence": "turn: a call after each turn; scene: one at each scene's close (cheaper, loses a third).",
        "prompts": "The roles whose prompts read the facts (actor); needs enabled.",
        "asked": "What brings in a fact the turn asks about: shared words, or similarity by the embedding model.",
        "close": "Close facts that ended without an event saying so, at each scene's close (scene) or never (off).",
        "in_place_of_recalled": "An actor's facts take the place of its recalled events by size.",
    },
    "server": {
        "host": "The address to listen on (127.0.0.1: this computer only; 0.0.0.0: the network).",
        "port": "The port to listen on.",
    },
}

CHOICES: dict[tuple[str, str], tuple[str, ...]] = {
    ("game", "mode"): GAME_MODES,
    ("game", "play_layer"): PLAY_LAYER_LEVELS,
    ("memory", "recall"): MEMORY_RECALLS,
    ("facts", "cadence"): FACT_CADENCES,
    ("facts", "asked"): FACT_ASKED,
    ("facts", "close"): FACT_CLOSES,
}
LISTS = {("facts", "prompts"): FACT_ROLES}
SECTIONS: dict[str, type] = {
    "game": GameSettings,
    "chat": ChatSettings,
    "memory": MemorySettings,
    "facts": FactsSettings,
    "server": ServerSettings,
}

THINKING = ["", *THINKING_LEVELS]
ENDPOINT_FIELDS: list[Field] = [
    Field(
        key="provider",
        kind="choice",
        choices=list(PROVIDERS),
        default="openai-compatible",
        hint="The kind of backend: any OpenAI-compatible server at base_url, or a hosted provider.",
    ),
    Field(
        key="base_url",
        kind="str",
        hint="The server's address, e.g. http://localhost:5001/v1 (a hosted provider needs none).",
    ),
    Field(key="model", kind="str", hint="The model's name as the server knows it."),
    Field(
        key="api_key_env",
        kind="str",
        hint="The env var holding the key (default: the provider's, e.g. OPENROUTER_API_KEY).",
    ),
    Field(
        key="api_key",
        kind="secret",
        hint="The key itself, stored in the file (prefer api_key_env). Never shown here.",
    ),
    Field(
        key="server",
        kind="choice",
        choices=["", *SERVERS],
        hint="Which server an openai-compatible endpoint is, for how thinking is sent (empty: asked).",
    ),
    Field(
        key="thinking",
        kind="choice",
        choices=THINKING,
        hint="How much the model thinks, in the provider's words (empty: the provider's default).",
    ),
    Field(
        key="temperature",
        kind="float",
        hint="Sampling temperature (empty: the engine's default per stage).",
    ),
    Field(
        key="max_tokens",
        kind="int",
        hint="The answer's cap in tokens, thinking included (empty: the stage's).",
    ),
    Field(
        key="context",
        kind="int",
        hint="The server's context size in tokens, when it does not report it.",
    ),
    Field(
        key="timeout",
        kind="float",
        default=240.0,
        hint="Seconds without data before a request fails.",
    ),
    Field(
        key="response_format",
        kind="choice",
        choices=["", *RESPONSE_FORMATS],
        hint="json_schema constrains a local planner's answers to their schema (default json_object).",
    ),
    Field(key="stop", kind="list", hint="Extra stop strings, comma-separated."),
    Field(
        key="extra",
        kind="json",
        hint='Backend-specific request fields as JSON, e.g. {"min_p": 0.05}; merged into the request.',
    ),
]
USE = Field(
    key="use",
    kind="choice",
    hint="The model it runs on, from the models above (empty: an endpoint written here).",
)
ROLE_FIELDS: list[Field] = [
    Field(
        key="use", kind="choice", hint="Run this stage on another model (empty: the role's own)."
    ),
    Field(key="thinking", kind="choice", choices=THINKING, hint="How much it thinks."),
    Field(key="temperature", kind="float", hint="Sampling temperature."),
    Field(key="max_tokens", kind="int", hint="The answer's cap in tokens, thinking included."),
    Field(key="extra", kind="json", hint="Request fields as JSON, merged over the model's extra."),
]

PLANNER_STAGES: dict[str, str] = {
    "interpreter": "Parses the player's input.",
    "director": "Plans the beat (and, at ingestion, the threads, opening scene and arc).",
    "actor": "One NPC's in-character decision.",
    "adjudicator": "Settles what happens; the latency bottleneck.",
    "continuity": "Checks the prose against what was decided.",
    "opening": "Plans the story's opening.",
    "chapter_opening": "Plans a new chapter's opening.",
    "epilogue": "Plans the epilogue.",
    "answer": "Reads the finale's answer.",
    "outcome": "Writes a chapter's outcome.",
    "arc_planner": "Plans the next chapter.",
    "choice_check": "Checks the plan does not put a choice made to the player again.",
    "terms": "At a close: the times and terms still open.",
    "direction": "At a close: the story's premise, question and possible endings.",
    "play_layer": "At a close: the card's secrets now out and goals now over.",
    "came_out": "At a close: what came out or was done in the chapter.",
    "promote": "Builds an actor for a person introduced in play.",
    "time_away": "What happened while the player was away.",
    "asks": "The list of what each NPC asked for.",
    "consolidate": "Memories of a closed scene ([memory] consolidation).",
    "chronicler": "The fact store's reader ([facts]).",
    "keeper": "A chat game's book ([chat] book).",
    "analyze": "Ingestion: the card's analysis, calendar, layout and gauges.",
    "characters": "Ingestion: one character's record.",
    "player": "Ingestion: fitting the player into the card.",
}
WRITER_STAGES: dict[str, str] = {
    "writer": "The story's prose.",
    "chat": "A chat game's reply.",
}


# --- reading -----------------------------------------------------------------------------------------------------


def _plain(value: object) -> object:
    """A tomlkit value as plain Python (tables as dicts, lists as lists)."""
    if hasattr(value, "unwrap"):
        return value.unwrap()  # pyrefly: ignore[missing-attribute] - tomlkit items
    return value


def _field(template: Field, table: dict, *, choices: list[str] | None = None) -> Field:
    raw = table.get(template.key)
    f = template.model_copy(deep=True)
    if choices is not None:
        f.choices = choices
    if f.kind == "secret":
        f.is_set = bool(raw)
        return f
    f.value = _plain(raw)
    return f


def _section_fields(name: str, table: dict) -> list[Field]:
    cls = SECTIONS[name]
    defaults = cls()
    out = []
    for dc_field in dataclasses.fields(cls):
        key = dc_field.name
        default = getattr(defaults, key)
        kind: Kind
        choices: list[str] = []
        if (name, key) in CHOICES:
            kind, choices = "choice", list(CHOICES[name, key])
        elif (name, key) in LISTS:
            kind, choices = "list", list(LISTS[name, key])
        elif isinstance(default, bool):
            kind = "bool"
        elif isinstance(default, int):
            kind = "int"
        elif isinstance(default, float):
            kind = "float"
        elif isinstance(default, tuple):
            kind = "list"
        else:
            kind = "str"
        value = _plain(table.get(key))
        out.append(
            Field(
                key=key,
                kind=kind,
                choices=choices,
                hint=HINTS.get(name, {}).get(key, ""),
                default=list(default) if isinstance(default, tuple) else default,
                value=value,
            )
        )
    return out


def _endpoint(name: str, table: dict, aliases: list[str], *, role: str = "") -> Endpoint:
    fields = [_field(t, table) for t in ENDPOINT_FIELDS]
    if role:
        fields.insert(0, _field(USE, table, choices=["", *aliases]))
    rows: list[RoleRow] = []
    if role:
        stages = PLANNER_STAGES if role == "planner" else WRITER_STAGES
        found = dict(table.get("roles") or {})
        for stage in [*stages, *(s for s in found if s not in stages)]:
            stage_table = dict(found.get(stage) or {})
            rows.append(
                RoleRow(
                    stage=stage,
                    hint=stages.get(stage, ""),
                    values={f.key: _plain(stage_table.get(f.key)) for f in ROLE_FIELDS},
                )
            )
    return Endpoint(name=name, original=name if not role else "", fields=fields, roles=rows)


def read_form(paths: Paths) -> SettingsForm:
    """The settings file as a form (an empty one when there is no file)."""
    doc = _document(paths)
    problem = ""
    try:
        load_settings(paths)
    except SettingsError as exc:
        problem = str(exc)
    models = dict(doc.get("models") or {})
    aliases = list(models)
    role_fields = [f.model_copy(deep=True) for f in ROLE_FIELDS]
    role_fields[0].choices = ["", *aliases]
    return SettingsForm(
        path=str(paths.config),
        problem=problem,
        sections=[
            Section(
                name=name,
                hint=SECTION_HINTS[name],
                fields=_section_fields(name, dict(doc.get(name) or {})),
            )
            for name in SECTIONS
        ],
        models=[_endpoint(a, dict(models[a]), aliases) for a in aliases],
        planner=_endpoint("planner", dict(doc.get("planner") or {}), aliases, role="planner"),
        writer=_endpoint("writer", dict(doc.get("writer") or {}), aliases, role="writer"),
        role_fields=role_fields,
        stages=[StageInfo(stage=s, hint=h, role="planner") for s, h in PLANNER_STAGES.items()]
        + [StageInfo(stage=s, hint=h, role="writer") for s, h in WRITER_STAGES.items()],
    )


def _document(paths: Paths) -> tomlkit.TOMLDocument:
    if not paths.config.exists():
        return tomlkit.document()
    try:
        return tomlkit.parse(paths.config.read_text(encoding="utf-8"))
    except Exception as exc:  # tomlkit raises its own parse errors
        raise SettingsError(f"{paths.config}: {exc}") from exc


# --- writing -----------------------------------------------------------------------------------------------------


def _value(f: Field, value: object, where: str) -> object:
    """The form's ``value`` for ``f`` as the file should hold it; SettingsError for one of the wrong kind."""
    bad = SettingsError(f"{CONFIG_NAME} [{where}]: {f.key} must be {f.kind}, got {value!r}")
    if f.kind == "bool":
        if not isinstance(value, bool):
            raise bad
        return value
    if f.kind == "int":
        if isinstance(value, bool) or not isinstance(value, int):
            raise bad
        return value
    if f.kind == "float":
        if isinstance(value, bool) or not isinstance(value, int | float):
            raise bad
        return float(value)
    if f.kind == "list":
        if not isinstance(value, list) or not all(isinstance(x, str) for x in value):
            raise bad
        return value
    if f.kind == "json":
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except json.JSONDecodeError as exc:
                raise SettingsError(
                    f"{CONFIG_NAME} [{where}]: {f.key} is not valid JSON: {exc}"
                ) from exc
        if not isinstance(value, dict):
            raise bad
        inline = tomlkit.inline_table()
        inline.update(value)
        return inline
    if not isinstance(value, str):
        raise bad
    return value


def _set(table: Any, f: Field, value: object, where: str) -> None:  # noqa: ANN401 - a tomlkit container
    """Set ``f`` in ``table`` (None or an empty text removes it; a secret left None stays as it is)."""
    if f.kind == "secret":
        if value is None:
            return
        if value == "":
            table.pop(f.key, None)
            return
    if value == "" and _plain(table.get(f.key)) == "":
        return  # an empty text the file sets stays
    if value is None or (value == "" and f.kind in ("str", "choice", "secret")):
        table.pop(f.key, None)
        return
    new = _value(f, value, where)
    old = table.get(f.key)
    if old is not None and _plain(old) == _plain(new) and type(_plain(old)) is type(_plain(new)):
        return  # unchanged: the file keeps it as written
    if old is not None and f.kind == "float" and _plain(old) == _plain(new):
        return  # 60 and 60.0
    table[f.key] = new


def _table(container: Any, key: str) -> Any:  # noqa: ANN401 - a tomlkit container
    """``container[key]``, made as a (super-)table if missing."""
    if key not in container:
        container[key] = tomlkit.table(is_super_table=key in ("models", "roles"))
    return container[key]


def _write_endpoint(table: Any, ep: Endpoint, where: str, templates: list[Field]) -> None:  # noqa: ANN401 - tomlkit
    given = {f.key: f for f in ep.fields}
    for t in templates:
        if t.key in given:
            g = given[t.key]
            _set(table, t, g.value, where)


def _write_roles(table: Any, rows: list[RoleRow], role: str) -> None:  # noqa: ANN401 - a tomlkit container
    roles = table.get("roles")
    for row in rows:
        values = {k: v for k, v in row.values.items() if v not in (None, "")}
        where = f"{role}.roles.{row.stage}"
        if roles is None and not values:
            continue
        roles = _table(table, "roles")
        if row.stage not in roles:
            if not values:
                continue
            roles[row.stage] = tomlkit.table()
        stage_table = roles[row.stage]
        for t in ROLE_FIELDS:
            _set(stage_table, t, row.values.get(t.key), where)
        if not stage_table:
            del roles[row.stage]
    if roles is not None and not roles:
        del table["roles"]


def apply_form(doc: tomlkit.TOMLDocument, form: SettingsForm) -> tomlkit.TOMLDocument:
    """``doc`` with the form's values written into it."""
    for section in form.sections:
        if section.name not in SECTIONS:
            continue
        templates = {f.key: f for f in _section_fields(section.name, {})}
        table = None
        for f in section.fields:
            t = templates.get(f.key)
            if t is None:
                continue
            if f.value is None and section.name not in doc:
                continue
            table = table if table is not None else _table(doc, section.name)
            _set(table, t, f.value, section.name)
        if table is not None and not table and section.name in doc:
            del doc[section.name]

    # the models: renamed ones keep what the form does not cover; those left out are removed
    old_models = doc.get("models")
    if old_models is not None and [(ep.name.strip(), ep.original) for ep in form.models] == [
        (a, a) for a in old_models
    ]:  # the same models: each is changed in place, so the file keeps its layout
        for ep in form.models:
            _write_endpoint(old_models[ep.original], ep, f"models.{ep.original}", ENDPOINT_FIELDS)
        form = form.model_copy(update={"models": []})
        old_models = None
        skip_models = True
    else:
        skip_models = False
    kept: dict[str, Any] = {}
    for ep in form.models:
        name = ep.name.strip()
        if not name:
            raise SettingsError(f"{CONFIG_NAME} [models]: a model needs a name")
        if name in kept:
            raise SettingsError(f"{CONFIG_NAME} [models]: two models are called {name!r}")
        source = old_models.get(ep.original) if old_models is not None and ep.original else None
        table = source if isinstance(source, Table) else tomlkit.table()
        _write_endpoint(table, ep, f"models.{name}", ENDPOINT_FIELDS)
        kept[name] = table
    if old_models is not None:
        for name in list(old_models):
            del old_models[name]
    if kept:
        models = _table(doc, "models")
        for name, table in kept.items():
            models[name] = table
    elif "models" in doc and not skip_models:
        del doc["models"]

    for ep, role in ((form.planner, "planner"), (form.writer, "writer")):
        values = [f for f in ep.fields if f.value not in (None, "")]
        if (
            role not in doc
            and not values
            and not any(v not in (None, "") for r in ep.roles for v in r.values.values())
        ):
            continue
        table = _table(doc, role)
        _write_endpoint(table, ep, role, [USE, *ENDPOINT_FIELDS])
        _write_roles(table, ep.roles, role)
    return doc


def save_form(paths: Paths, form: SettingsForm) -> SettingsForm:
    """Write the form into the settings file, if the settings it gives can be used; SettingsError (the file left as
    it was) if not. The form as now read."""
    doc = apply_form(_document(paths), form)
    text = tomlkit.dumps(doc)
    trial = paths.config.with_name(f"{paths.config.name}.check")
    try:
        write_atomic(trial, text)
        load_settings(replace(paths, config=trial))
    finally:
        trial.unlink(missing_ok=True)
    write_atomic(paths.config, text)
    return read_form(paths)
