from agentic_tavern import config
from agentic_tavern.config import load_models
from agentic_tavern.llm import Models, clean_prose


def _clear_env(monkeypatch):
    for prefix in ("LLM", "WRITER"):
        for key in ("BASE_URL", "API_KEY", "MODEL"):
            monkeypatch.delenv(f"{prefix}_{key}", raising=False)


def test_writer_falls_back_to_planner(tmp_path, monkeypatch):
    _clear_env(monkeypatch)
    (tmp_path / "llm-access.txt").write_text(
        "LiteLLM instance: https://cloud.example\nAPI key: k\nModel name: big\n"
    )
    cfg = load_models(tmp_path / "missing.toml", root=tmp_path)
    assert cfg["planner"].base_url == "https://cloud.example/v1" and cfg["planner"].model == "big"
    assert (
        cfg["writer"].model == "big"
        and cfg["writer"].role == "writer"
        and "fallback" in cfg["writer"].source
    )
    assert Models.from_configs(cfg).single_model


def test_local_access_file_becomes_writer(tmp_path, monkeypatch):
    _clear_env(monkeypatch)
    (tmp_path / "llm-access.txt").write_text(
        "LiteLLM instance: https://cloud.example\nAPI key: k\nModel name: big\n"
    )
    (tmp_path / "llm-access-local.txt").write_text(
        "host: http://localhost:5001/v1\nno API key\nmodel name: gem\n"
    )
    cfg = load_models(tmp_path / "missing.toml", root=tmp_path)
    assert cfg["writer"].base_url == "http://localhost:5001/v1" and cfg["writer"].model == "gem"
    assert cfg["writer"].api_key == "none"
    assert not Models.from_configs(cfg).single_model


def test_models_toml_wins(tmp_path, monkeypatch):
    _clear_env(monkeypatch)
    monkeypatch.setenv("MY_KEY", "secret")
    toml = tmp_path / "models.toml"
    toml.write_text(
        '[planner]\nbase_url = "https://p.example"\napi_key_env = "MY_KEY"\nmodel = "p"\n\n'
        '[writer]\nbase_url = "http://localhost:8080"\nmodel = "w"\ntemperature = 1.1\n'
        'stop = ["\\nUser:"]\n[writer.extra]\nmin_p = 0.05\n'
    )
    cfg = load_models(toml, root=tmp_path)
    assert cfg["planner"].api_key == "secret" and cfg["planner"].source == "models.toml"
    w = cfg["writer"]
    assert (
        w.base_url == "http://localhost:8080/v1"
        and w.temperature == 1.1
        and w.extra == {"min_p": 0.05}
    )
    assert w.stop == ("\nUser:",)


def test_clean_prose():
    assert clean_prose("Narrator: The door opens.") == "The door opens."
    assert (
        clean_prose('She smiles. "Come in," she says. Then the light goes', truncated=True)
        == 'She smiles. "Come in," she says.'
    )


def test_game_settings_from_models_toml(tmp_path):
    import pytest

    from agentic_tavern.config import GameSettings, load_game_settings

    assert load_game_settings(tmp_path / "missing.toml") == GameSettings()  # defaults: 30 / 10 / 10
    path = tmp_path / "models.toml"
    path.write_text(
        "[game]\nactor_recent_events = 15\nactor_event_chunk = 5\nactor_own_events = 0\n"
    )
    assert load_game_settings(path) == GameSettings(
        actor_recent_events=15, actor_event_chunk=5, actor_own_events=0
    )
    for bad in (
        "actor_recent_event = 15",
        "actor_recent_events = -1",
        "actor_recent_events = 2.5",
        "actor_recent_events = 5\nactor_event_chunk = 6",
        "actor_event_chunk = 0",
    ):
        path.write_text(f"[game]\n{bad}\n")
        with pytest.raises(RuntimeError, match=r"\[game\]"):
            load_game_settings(path)


def test_example_models_toml_game_section_matches_defaults():
    from agentic_tavern.config import PROJECT_ROOT, GameSettings, load_game_settings

    assert load_game_settings(PROJECT_ROOT / "models.example.toml") == GameSettings()


def test_timeout_per_model(tmp_path, monkeypatch):
    from agentic_tavern.llm import TIMEOUT_S, LLMClient

    _clear_env(monkeypatch)
    path = tmp_path / "models.toml"
    path.write_text(
        '[planner]\nbase_url = "http://cloud"\nmodel = "big"\n'
        '[writer]\nbase_url = "http://localhost:5001"\nmodel = "gem"\ntimeout = 900\n'
    )
    cfg = load_models(path, root=tmp_path)
    assert cfg["writer"].timeout == 900 and cfg["planner"].timeout is None
    assert LLMClient(cfg["writer"])._client.timeout == 900
    assert LLMClient(cfg["planner"])._client.timeout == TIMEOUT_S


def test_timeout_applies_to_an_endpoint_from_elsewhere(tmp_path, monkeypatch):
    _clear_env(monkeypatch)
    (tmp_path / "llm-access.txt").write_text(
        "LiteLLM instance: https://cloud.example\nAPI key: k\nModel name: big\n"
    )
    (tmp_path / "llm-access-local.txt").write_text(
        "host: http://localhost:5001/v1\nmodel name: gem\n"
    )
    path = tmp_path / "models.toml"
    path.write_text(
        "[writer]\ntimeout = 900\n"
    )  # no endpoint here: it comes from llm-access-local.txt
    cfg = load_models(path, root=tmp_path)
    assert (
        cfg["writer"].model == "gem"
        and cfg["writer"].timeout == 900
        and cfg["planner"].timeout is None
    )


def test_models_fingerprint_changes_with_the_config_files(tmp_path):
    models = tmp_path / "models.toml"
    before = config.models_fingerprint(models, tmp_path)
    assert config.models_fingerprint(models, tmp_path) == before
    (tmp_path / "llm-access.txt").write_text("Model: m\n", encoding="utf-8")
    after = config.models_fingerprint(models, tmp_path)
    assert after != before
    models.write_text("[planner]\n", encoding="utf-8")
    assert config.models_fingerprint(models, tmp_path) != after
