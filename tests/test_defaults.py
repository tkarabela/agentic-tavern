"""The shipped cards and players are copied into a new data folder, once."""

from agentic_tavern import defaults
from agentic_tavern.api.deps import Services
from agentic_tavern.cards import load_cards
from agentic_tavern.settings import PROJECT_ROOT, Paths
from agentic_tavern.storage import PlayerStore


def shipped(paths: Paths) -> None:
    (paths.defaults / "cards").mkdir(parents=True)
    (paths.defaults / "cards" / "a.card.png").write_bytes(b"png")
    (paths.defaults / "players").mkdir()
    (paths.defaults / "players" / "kael.json").write_text('{"name": "Kael"}', encoding="utf-8")


def test_a_new_data_folder_gets_the_defaults(tmp_path):
    paths = Paths.under(tmp_path)
    shipped(paths)
    assert defaults.seed(paths) == ["cards", "players"]
    assert (paths.cards / "a.card.png").read_bytes() == b"png"
    assert [p["profile"].name for p in PlayerStore(paths.players).list()] == ["Kael"]


def test_a_folder_that_exists_is_the_users_and_is_never_filled_again(tmp_path):
    paths = Paths.under(tmp_path)
    shipped(paths)
    paths.players.mkdir(parents=True)  # the user deleted every player
    assert defaults.seed(paths) == ["cards"]
    (paths.cards / "a.card.png").unlink()
    assert defaults.seed(paths) == []
    assert not list(paths.cards.iterdir()) and not list(paths.players.iterdir())


def test_the_app_seeds_on_start_and_nothing_ships_without_a_defaults_folder(tmp_path):
    paths = Paths.under(tmp_path)
    Services.under(paths)
    assert not paths.cards.exists()  # no default/ under tmp_path
    shipped(paths)
    Services.under(paths)
    assert [p.name for p in paths.cards.iterdir()] == ["a.card.png"]


def test_the_checkout_ships_six_cards_and_six_players_with_portraits():
    default = PROJECT_ROOT / "default"
    cards, errors = load_cards(default / "cards")
    assert not errors and len(cards) == 6
    players = PlayerStore(default / "players").list()
    assert len(players) == 6 and all(p["portrait"] for p in players)
