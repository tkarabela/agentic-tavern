from agentic_tavern.config import load_models
from agentic_tavern.llm import Models, clean_prose


def _clear_env(monkeypatch):
    for prefix in ("LLM", "WRITER"):
        for key in ("BASE_URL", "API_KEY", "MODEL"):
            monkeypatch.delenv(f"{prefix}_{key}", raising=False)


def test_writer_falls_back_to_planner(tmp_path, monkeypatch):
    _clear_env(monkeypatch)
    (tmp_path / "llm-access.txt").write_text("LiteLLM instance: https://cloud.example\nAPI key: k\nModel name: big\n")
    cfg = load_models(tmp_path / "missing.toml", root=tmp_path)
    assert cfg["planner"].base_url == "https://cloud.example/v1" and cfg["planner"].model == "big"
    assert cfg["writer"].model == "big" and cfg["writer"].role == "writer" and "fallback" in cfg["writer"].source
    assert Models.from_configs(cfg).single_model


def test_local_access_file_becomes_writer(tmp_path, monkeypatch):
    _clear_env(monkeypatch)
    (tmp_path / "llm-access.txt").write_text("LiteLLM instance: https://cloud.example\nAPI key: k\nModel name: big\n")
    (tmp_path / "llm-access-local.txt").write_text("host: http://localhost:5001/v1\nno API key\nmodel name: gem\n")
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
    assert w.base_url == "http://localhost:8080/v1" and w.temperature == 1.1 and w.extra == {"min_p": 0.05}
    assert w.stop == ("\nUser:",)


def test_clean_prose():
    assert clean_prose("Narrator: The door opens.") == "The door opens."
    assert clean_prose('She smiles. "Come in," she says. Then the light goes', truncated=True) == 'She smiles. "Come in," she says.'
