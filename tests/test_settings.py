import os

import pytest

from agentic_tavern import settings as S
from agentic_tavern.llm.client import TIMEOUT_S, LLMClient, clean_prose
from agentic_tavern.llm.models import Models, ModelsProvider
from agentic_tavern.settings import (
    GameSettings,
    MemorySettings,
    Paths,
    ServerSettings,
    SettingsError,
    SettingsSource,
    load_settings,
)


def _load(tmp_path, text: str) -> S.Settings:
    paths = Paths.under(tmp_path)
    paths.config.parent.mkdir(parents=True, exist_ok=True)
    paths.config.write_text(text, encoding="utf-8")
    return load_settings(paths)


def test_without_a_file_there_are_defaults_but_no_models(tmp_path):
    settings = load_settings(Paths.under(tmp_path))
    assert settings.game == GameSettings() and settings.memory == MemorySettings()
    assert settings.server == ServerSettings()
    with pytest.raises(SettingsError, match=r"\[planner\]"):
        settings.models()


def test_writer_falls_back_to_planner(tmp_path):
    planner, writer = _load(
        tmp_path, '[planner]\nbase_url = "https://cloud.example"\napi_key = "k"\nmodel = "big"\n'
    ).models()
    assert planner.base_url == "https://cloud.example/v1" and planner.source == "tavern.toml"
    assert writer.model == "big" and writer.role == "writer" and "fallback" in writer.source
    assert Models(LLMClient(planner), LLMClient(writer)).single_model


def test_planner_and_writer_from_their_sections(tmp_path, monkeypatch):
    monkeypatch.setenv("MY_KEY", "secret")
    planner, writer = _load(
        tmp_path,
        '[planner]\nbase_url = "https://p.example"\napi_key_env = "MY_KEY"\nmodel = "p"\n\n'
        '[writer]\nbase_url = "http://localhost:8080"\nmodel = "w"\ntemperature = 1.1\n'
        'stop = ["\\nUser:"]\n[writer.extra]\nmin_p = 0.05\n',
    ).models()
    assert planner.api_key == "secret"
    assert writer.base_url == "http://localhost:8080/v1" and writer.api_key == "none"
    assert writer.temperature == 1.1 and writer.extra == {"min_p": 0.05}
    assert writer.stop == ("\nUser:",)
    assert not Models(LLMClient(planner), LLMClient(writer)).single_model


def test_timeout_and_context_per_model(tmp_path):
    planner, writer = _load(
        tmp_path,
        '[planner]\nbase_url = "http://cloud"\nmodel = "big"\n'
        '[writer]\nbase_url = "http://localhost:5001"\nmodel = "gem"\ntimeout = 900\ncontext = 32768\n',
    ).models()
    assert writer.timeout == 900 and planner.timeout is None
    assert writer.context == 32768 and planner.context is None
    assert LLMClient(writer)._client.timeout == 900
    assert LLMClient(planner)._client.timeout == TIMEOUT_S


def test_a_writer_without_an_endpoint_tunes_the_planner_fallback(tmp_path):
    _, writer = _load(
        tmp_path,
        '[planner]\nbase_url = "http://cloud"\nmodel = "big"\ncontext = 16384\n'
        "[writer]\ntimeout = 900\n[writer.roles.writer]\ntemperature = 1.0\n",
    ).models()
    assert writer.model == "big" and writer.timeout == 900 and writer.context == 16384
    assert writer.roles == {"writer": {"temperature": 1.0}}


@pytest.mark.parametrize(
    ("text", "match"),
    [
        ("[model]\n", "unknown section"),
        ('[planner]\nuse = "cloud"\n', r"names no \[models\.cloud\] \(known: none defined\)"),
        ('[models.cloud]\nmodel = "m"\n', r"\[models\.cloud\]: needs base_url"),
        (
            '[models.cloud]\nbase_url = "http://x"\nmodel = "m"\n[planner]\nuse = "cloud"\nmodel = "n"\n',
            r"model beside use = 'cloud'",
        ),
        (
            '[planner]\nbase_url = "http://x"\nmodel = "m"\n[planner.roles.director]\nbase_url = "http://y"\n',
            r"planner\.roles\.director.*use = \"<alias>\"",
        ),
        (
            '[planner]\nbase_url = "http://x"\nmodel = "m"\n[planner.roles.director]\nuse = "cloud"\n',
            r"planner\.roles\.director\]: use = 'cloud' names no",
        ),
        ('[planner]\nbase_url = "http://x"\nmodel = "m"\nmodle = "m"\n', "modle"),
        ("[writer]\ncontext = 0\n", "context"),
        ('[planner]\nbase_url = "http://x"\nmodel = "m"\ntimeout = -1\n', "timeout"),
        ("[server]\nport = 70000\n", "port"),
        ("[server]\nhost = 1\n", "host"),
        ("[game\n", "tavern.toml"),
    ],
)
def test_invalid_settings_say_what_is_wrong(tmp_path, text, match):
    with pytest.raises(SettingsError, match=match):
        _load(tmp_path, text)


def test_game_settings(tmp_path):
    settings = _load(
        tmp_path,
        "[game]\nactor_recent_events = 15\nactor_event_chunk = 5\nactor_own_events = 0\n"
        "continuity_check = false\n",
    )
    assert settings.game == GameSettings(
        actor_recent_events=15, actor_event_chunk=5, actor_own_events=0, continuity_check=False
    )
    for bad in (
        "actor_recent_event = 15",
        "actor_recent_events = -1",
        "actor_recent_events = 2.5",
        "actor_recent_events = 5\nactor_event_chunk = 6",
        "actor_event_chunk = 0",
        "continuity_check = 0",
    ):
        with pytest.raises(SettingsError, match=r"\[game\]"):
            _load(tmp_path, f"[game]\n{bad}\n")


def test_memory_settings(tmp_path):
    assert MemorySettings().recalls  # on by default (TASK-009)
    assert not _load(tmp_path, '[memory]\nrecall = "recent"\n').memory.recalls
    s = _load(tmp_path, "[memory]\nrecall_recent = 40\nconsolidation = true\n").memory
    assert s.recalls and s.recall_recent == 40 and s.consolidation and s.recall_chunk == 10
    for bad in (
        'recall = "yes"',
        "recall = true",
        "recall_recent = true",
        "recall_recent = -1",
        "recall_chunk = 0",
        "embed_model = 3",
        'embed_model = "some/model"',  # no ONNX export (TASK-009)
        "colour = 1",
    ):
        with pytest.raises(SettingsError, match=r"\[memory\]"):
            _load(tmp_path, f"[memory]\n{bad}\n")


# TASK-079: [nlp]'s old keys, and the same settings in [memory]'s new ones
OLD_NLP = (
    "[nlp]\nmemory = true\nmemory_recent = 20\nmemory_chunk = 5\n"
    'embed_model = "Qwen/Qwen3-Embedding-0.6B"\nthreads = 4\n'
    "[memory]\nconsolidation = true\n"
)
NEW_MEMORY = (
    '[memory]\nrecall = "similarity"\nrecall_recent = 20\nrecall_chunk = 5\n'
    'embed_model = "Qwen/Qwen3-Embedding-0.6B"\nembed_threads = 4\nconsolidation = true\n'
)


def test_the_old_nlp_keys_load_to_the_same_settings(tmp_path):
    old, new = _load(tmp_path, OLD_NLP), _load(tmp_path, NEW_MEMORY)
    assert old == new and new.memory.recalls and new.memory.embed_threads == 4
    recent = _load(tmp_path, '[memory]\nrecall = "recent"\n')
    assert _load(tmp_path, "[nlp]\nmemory = false\n") == recent
    assert _load(tmp_path, "[nlp]\nmemory = false\n").memory.recall == "recent"


def test_an_old_key_beside_its_new_one_is_an_error_naming_both(tmp_path):
    for old, new in (
        ("memory = true", 'recall = "similarity"'),
        ("memory_recent = 20", "recall_recent = 20"),
        ("threads = 2", "embed_threads = 2"),
        ('embed_model = "a"', 'embed_model = "a"'),
    ):
        key, new_key = old.split(" =")[0], new.split(" =")[0]
        with pytest.raises(SettingsError, match=rf"\[nlp\] {key} and \[memory\] {new_key}"):
            _load(tmp_path, f"[nlp]\n{old}\n[memory]\n{new}\n")


def test_old_nlp_keys_are_checked_and_noted_once(tmp_path, monkeypatch, caplog):
    for bad in ("memory = 1", "memory_recent = true", "colour = 1"):
        with pytest.raises(SettingsError, match=r"\[nlp\]"):
            _load(tmp_path, f"[nlp]\n{bad}\n")
    monkeypatch.setattr(S, "_noted", set())
    with caplog.at_level("WARNING", logger="agentic_tavern.settings"):
        _load(tmp_path, OLD_NLP)
        _load(tmp_path, OLD_NLP)
    notes = [r.getMessage() for r in caplog.records]
    assert sum("[nlp] memory is now [memory] recall" in n for n in notes) == 1
    assert sum("[nlp] threads is now [memory] embed_threads" in n for n in notes) == 1


def test_the_removed_checks_load_with_a_note(tmp_path, monkeypatch, caplog):
    monkeypatch.setattr(S, "_noted", set())
    old = (
        "[nlp]\nnames = true\nagency = true\nmoments = true\n"
        'ner_model = "en_core_web_trf"\nnli_model = "x"\nnli_int8 = true\nmoment_threshold = 0.8\n'
    )
    with caplog.at_level("WARNING", logger="agentic_tavern.settings"):
        assert _load(tmp_path, old) == _load(tmp_path, "")
    assert "[nlp] moments: that check was removed (TASK-079)" in caplog.text


def test_the_example_file_holds_the_defaults(monkeypatch):
    monkeypatch.setenv("OPENCODE_API_KEY", "k")  # its cloud model is on opencode go (TASK-103)
    example = load_settings(
        Paths.from_env({"TAVERN_CONFIG": str(S.PROJECT_ROOT / "tavern.example.toml")})
    )
    assert example.game == GameSettings() and example.memory == MemorySettings()
    assert example.server == ServerSettings()
    assert (
        example.planner is not None and example.planner.roles
    )  # the documented per-stage overrides


def test_settings_are_read_again_when_the_file_changes(tmp_path):
    source = SettingsSource(Paths.under(tmp_path))
    models = ModelsProvider(source)
    with pytest.raises(SettingsError):
        models.get()
    source.paths.config.parent.mkdir(parents=True, exist_ok=True)
    source.paths.config.write_text('[planner]\nbase_url = "http://a"\nmodel = "m"\n')
    first = models.get()
    assert models.get() is first and source.get() is source.get()
    source.paths.config.parent.mkdir(parents=True, exist_ok=True)
    source.paths.config.write_text(
        '[planner]\nbase_url = "http://b"\nmodel = "m"\n[game]\nactor_own_events = 3\n'
    )
    os.utime(source.paths.config, ns=(1, 1))  # a different mtime even on coarse file-system clocks
    assert source.get().game.actor_own_events == 3
    assert models.get() is not first and models.get().planner.config.base_url == "http://b/v1"
    source.paths.config.parent.mkdir(parents=True, exist_ok=True)
    source.paths.config.write_text("[game]\nactor_own_events = -1\n")
    with pytest.raises(SettingsError):
        source.get()


def test_env_vars_say_only_where_things_are(tmp_path):
    paths = Paths.from_env(
        {"TAVERN_CONFIG": str(tmp_path / "x.toml"), "TAVERN_GAMES_DIR": str(tmp_path / "g")},
        tmp_path,
    )
    assert paths.config == tmp_path / "x.toml" and paths.games == tmp_path / "g"
    assert paths.runs == tmp_path / "data" / "runs" and paths.cards == tmp_path / "data" / "cards"

    moved = Paths.from_env({"TAVERN_DATA_DIR": str(tmp_path / "d")}, tmp_path)
    assert (moved.cards, moved.players, moved.cache) == (
        tmp_path / "d" / "cards",
        tmp_path / "d" / "players",
        tmp_path / "d" / "cache",
    )
    assert (
        moved.config == tmp_path / "d" / "tavern.toml"
    )  # TASK-104.5: the settings live with the data


def test_clean_prose():
    assert clean_prose("Narrator: The door opens.") == "The door opens."
    assert (
        clean_prose('She smiles. "Come in," she says. Then the light goes', truncated=True)
        == 'She smiles. "Come in," she says.'
    )


def test_data_lives_in_the_checkout_or_where_an_installed_package_is_started(tmp_path, monkeypatch):
    checkout, elsewhere = tmp_path / "checkout", tmp_path / "elsewhere"
    checkout.mkdir()
    elsewhere.mkdir()
    (checkout / "pyproject.toml").write_text("")
    monkeypatch.chdir(elsewhere)
    assert S._root(checkout) == checkout
    assert S._root(tmp_path / "site-packages-parent") == elsewhere


def test_an_installed_package_serves_its_own_build_of_the_gui(tmp_path):
    package, checkout = tmp_path / "agentic_tavern", tmp_path / "checkout"
    assert S._frontend(package, checkout) == checkout / "frontend" / "dist"
    (package / "frontend").mkdir(parents=True)
    (package / "frontend" / "index.html").write_text("")
    assert S._frontend(package, checkout) == package / "frontend"


def test_the_shipped_defaults_are_in_the_package_or_the_checkout(tmp_path):
    package, checkout = tmp_path / "agentic_tavern", tmp_path / "checkout"
    assert S._defaults(package, checkout) == checkout / "default"
    (package / "default").mkdir(parents=True)
    assert S._defaults(package, checkout) == package / "default"


ALIASES = (
    '[models.local]\nbase_url = "http://localhost:8080"\nmodel = "gemma"\ncontext = 32768\n'
    "extra = { chat_template_kwargs = { enable_thinking = false } }\n"
    '[models.cloud]\nbase_url = "https://cloud.test/api"\nmodel = "deepseek"\napi_key_env = "CLOUD_KEY"\n'
    "temperature = 0.3\n"
)


def test_models_are_defined_once_and_used_by_alias(tmp_path, monkeypatch):
    monkeypatch.setenv("CLOUD_KEY", "sk-cloud")
    planner, writer = _load(
        tmp_path,
        ALIASES + '[planner]\nuse = "local"\ntemperature = 0.4\nextra = { min_p = 0.1 }\n'
        '[writer]\nuse = "cloud"\ntemperature = 0.9\n',
    ).models()
    assert (planner.model, planner.base_url, planner.alias) == (
        "gemma",
        "http://localhost:8080/v1",
        "local",
    )
    assert (
        planner.context == 32768 and planner.temperature == 0.4
    )  # the section's settings over the alias's
    assert planner.extra == {"chat_template_kwargs": {"enable_thinking": False}, "min_p": 0.1}
    assert planner.source == "tavern.toml [models.local]" and not planner.routes
    assert (writer.model, writer.api_key, writer.temperature) == ("deepseek", "sk-cloud", 0.9)


def test_a_stage_runs_on_the_model_its_use_names(tmp_path, monkeypatch):
    monkeypatch.setenv("CLOUD_KEY", "sk-cloud")
    planner, _ = _load(
        tmp_path,
        ALIASES + '[planner]\nuse = "local"\ntemperature = 0.4\n'
        "[planner.roles.interpreter]\ntemperature = 0.1\n"
        '[planner.roles.continuity]\nuse = "local"\nmax_tokens = 2000\n'
        '[planner.roles.director]\nuse = "cloud"\nextra = { reasoning = { effort = "low" } }\n'
        '[planner.roles.adjudicator]\nuse = "cloud"\n',
    ).models()
    # stages on the planner's own model keep their overrides there (``use`` naming it changes nothing)
    assert planner.roles == {
        "interpreter": {"temperature": 0.1},
        "continuity": {"max_tokens": 2000},
    }
    assert set(planner.routes) == {"director", "adjudicator"}
    cloud = planner.routes["director"]
    assert planner.routes["adjudicator"] is cloud  # one config per alias
    assert (cloud.model, cloud.base_url, cloud.api_key) == (
        "deepseek",
        "https://cloud.test/api/v1",
        "sk-cloud",
    )
    assert cloud.role == "planner" and cloud.alias == "cloud"
    # the alias's settings, then the stage's own; the [planner] temperature is the local model's and stays there
    assert cloud.temperature == 0.3 and cloud.context is None and cloud.extra == {}
    assert cloud.roles == {
        "director": {"extra": {"reasoning": {"effort": "low"}}},
        "adjudicator": {},
    }


def test_the_inline_form_still_works_and_its_stages_may_use_an_alias(tmp_path, monkeypatch):
    monkeypatch.setenv("CLOUD_KEY", "sk-cloud")
    planner, writer = _load(
        tmp_path,
        ALIASES + '[planner]\nbase_url = "http://localhost:5001"\nmodel = "inline"\n'
        '[planner.roles.director]\nuse = "cloud"\n[writer.roles.writer]\nuse = "local"\n',
    ).models()
    assert planner.model == "inline" and planner.alias == "" and planner.source == "tavern.toml"
    assert planner.routes["director"].model == "deepseek"
    # the writer is the planner, and its own stage is routed to the local alias
    assert writer.model == "inline" and set(writer.routes) == {"writer"} and not writer.roles
    assert writer.routes["writer"].model == "gemma" and writer.routes["writer"].role == "writer"
