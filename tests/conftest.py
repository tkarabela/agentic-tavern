import pytest

from agentic_tavern import config


@pytest.fixture(autouse=True)
def default_game_settings(monkeypatch):
    """Tests never depend on the developer's local models.toml [game] section."""
    monkeypatch.setattr(config, "_game_settings", config.GameSettings())
