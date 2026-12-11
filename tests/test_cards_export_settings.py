"""TASK-104.3 to TASK-104.5: cards edited and downloaded, games downloaded, the settings form, the settings in the data
folder and the server from the environment."""

import json
import shutil
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from agentic_tavern import card_files
from agentic_tavern.api.app import create_app
from agentic_tavern.api.deps import Services
from agentic_tavern.cards import card_json_from_png, load_card
from agentic_tavern.game import export, story, transcript
from agentic_tavern.game.enums import EntryKind
from agentic_tavern.settings import (
    PROJECT_ROOT,
    Paths,
    SettingsError,
    load_settings,
    move_old_config,
)
from agentic_tavern.settings_form import read_form, save_form

DEFAULT_CARDS = PROJECT_ROOT / "default" / "cards"


@pytest.fixture
def paths(tmp_path) -> Paths:
    paths = Paths.under(tmp_path)
    paths.cards.mkdir(parents=True)
    paths.players.mkdir(parents=True)
    return paths


@pytest.fixture
def client(paths):
    with TestClient(create_app(Services.under(paths))) as c:
        yield c


# --- TASK-104.3: cards ------------------------------------------------------------------------------------------


def test_a_card_is_made_from_scratch_edited_and_downloaded(client, paths):
    r = client.post("/api/cards", json={"data": {"name": "Nova", "first_mes": "Hi."}})
    assert r.status_code == 200
    nova = r.json()
    assert nova["card"]["name"] == "Nova" and nova["card"]["source_file"] == "nova.json"
    assert client.post("/api/cards", json={"data": {"description": "no name"}}).status_code == 400

    raw = client.get(f"/api/cards/{nova['card_id']}/raw").json()
    assert raw["spec"] == "chara_card_v2" and raw["data"]["alternate_greetings"] == []
    raw["data"]["description"] = "A pilot."
    raw["data"]["alternate_greetings"] = ["Hello again."]
    raw["data"]["extensions"] = {"someone_elses": {"kept": True}}
    saved = client.put(f"/api/cards/{nova['card_id']}/raw", json=raw).json()
    assert saved["card_id"] != nova["card_id"]  # the id follows the content
    assert saved["card"]["greetings"] == 2
    assert client.get(f"/api/cards/{nova['card_id']}").status_code == 404
    again = client.get(f"/api/cards/{saved['card_id']}/raw").json()
    assert again["data"]["extensions"] == {"someone_elses": {"kept": True}}

    # a JSON card downloads as a PNG card with a plain image, which the engine reads back
    r = client.get(f"/api/cards/{saved['card_id']}/download?format=png")
    assert (
        r.headers["content-type"] == "image/png" and "nova.png" in r.headers["content-disposition"]
    )
    (paths.cards / "back.png").write_bytes(r.content)
    back = load_card(paths.cards / "back.png")
    assert back.description == "A pilot." and back.alternate_greetings == ["Hello again."]
    assert json.loads(client.get(f"/api/cards/{saved['card_id']}/download?format=json").content)[
        "data"
    ]["name"] == ("Nova")


def test_a_png_card_keeps_its_image_when_edited_and_takes_a_new_one(client, paths):
    source = next(DEFAULT_CARDS.glob("*.png"))
    shutil.copy(source, paths.cards / "c.png")
    [card] = client.get("/api/cards").json()["cards"]
    raw = client.get(f"/api/cards/{card['card_id']}/raw").json()
    raw["data"]["scenario"] = "Changed."
    saved = client.put(f"/api/cards/{card['card_id']}/raw", json=raw).json()
    data = (paths.cards / "c.png").read_bytes()
    assert load_card(paths.cards / "c.png").scenario == "Changed."
    # the image is the same, its card chunks replaced (both, V2 and V3)
    assert card_files.without_card(data) == card_files.without_card(source.read_bytes())
    assert json.loads(card_json_from_png(data))["spec"] == "chara_card_v3"
    assert b"chara\0" in data

    # a JSON card given an image becomes a PNG card
    nova = client.post("/api/cards", json={"data": {"name": "Nova"}}).json()
    r = client.put(
        f"/api/cards/{nova['card_id']}/image",
        content=card_files.placeholder_png(4, 4),
        headers={"Content-Type": "image/png"},
    )
    assert r.json()["card"]["avatar"] and not (paths.cards / "nova.json").exists()
    assert load_card(paths.cards / "nova.png").name == "Nova"
    bad = client.put(f"/api/cards/{saved['card_id']}/image", content=b"GIF89a")
    assert bad.status_code == 400


def test_a_card_file_is_imported_and_deleted(client, paths):
    data = next(DEFAULT_CARDS.glob("*.png")).read_bytes()
    r = client.post("/api/cards/import?name=Mine.png", content=data)
    assert r.status_code == 200 and r.json()["card"]["source_file"] == "mine.png"
    assert client.post("/api/cards/import?name=x.json", content=b"{}").status_code == 400
    cid = r.json()["card_id"]
    assert client.delete(f"/api/cards/{cid}").status_code == 200
    assert client.get("/api/cards").json()["cards"] == []


def test_v1_cards_are_lifted_into_the_v2_shape():
    raw = card_files.shaped({"name": "Old", "description": "d"})
    assert raw["spec"] == "chara_card_v2" and raw["data"]["name"] == "Old"
    assert raw["data"]["tags"] == []


# --- TASK-104.4: a game downloaded ------------------------------------------------------------------------------


def test_a_game_downloads_as_markdown_and_a_sillytavern_chat(base_state):
    game = story.new_game(base_state, "first")
    game.title = "The shard"
    transcript.add(game, EntryKind.PROSE, text="The bar is loud.")
    transcript.add(game, EntryKind.STEP)  # pipeline steps and system lines stay out
    transcript.add(game, EntryKind.PLAYER, text="I sit down.")
    transcript.add(game, EntryKind.SYSTEM, text="Turn failed")
    transcript.add(game, EntryKind.PROSE, text="Lucy looks up.")
    transcript.add(game, EntryKind.CHAPTER, text="Chapter 1 complete")

    md = export.markdown(game)
    assert md.startswith("# The shard\n")
    assert (
        md.index("The bar is loud.")
        < md.index("**Kael:** I sit down.")
        < md.index("Lucy looks up.")
    )
    assert "## Chapter 1 complete" in md and "Turn failed" not in md

    lines = [json.loads(line) for line in export.sillytavern(game).splitlines()]
    assert lines[0]["user_name"] == "Kael" and lines[0]["character_name"] == "Test"
    assert "chat_metadata" in lines[0]
    assert [(m["name"], m["is_user"], m["is_system"], m["mes"]) for m in lines[1:]] == [
        ("Test", False, False, "The bar is loud."),
        ("Kael", True, False, "I sit down."),
        ("Test", False, False, "Lucy looks up."),
        ("Test", False, True, "Chapter 1 complete"),
    ]


def test_the_download_route_names_the_file(client, paths, base_state):
    game = story.new_game(base_state, "first")
    game.title = "The shard"
    transcript.add(game, EntryKind.PROSE, text="The bar is loud.")
    Services.under(paths).storage.games.save(game)
    r = client.get(f"/api/games/{game.game_id}/download?format=jsonl")
    assert r.status_code == 200 and 'filename="The shard.jsonl"' in r.headers["content-disposition"]
    assert client.get(f"/api/games/{game.game_id}/download?format=pdf").status_code == 422


# --- TASK-104.5: settings ------------------------------------------------------------------------------------------


def config_at(paths: Paths, text: str) -> Paths:
    paths.config.parent.mkdir(parents=True, exist_ok=True)
    paths.config.write_text(text, encoding="utf-8")
    return paths


def test_the_form_round_trips_the_example_and_keeps_its_comments(paths, monkeypatch):
    monkeypatch.setenv("OPENCODE_API_KEY", "k")
    example = (PROJECT_ROOT / "tavern.example.toml").read_text(encoding="utf-8")
    config_at(paths, example)
    form = read_form(paths)
    assert not form.problem
    game = {f.key: f for f in next(s for s in form.sections if s.name == "game").fields}
    assert game["chapter_turns"].value == 20 and game["chapter_turns"].hint
    assert game["mode"].kind == "choice" and game["mode"].choices == ["staged", "chat"]
    assert save_form(paths, form) and paths.config.read_text(encoding="utf-8") == example

    form = read_form(paths)
    game = {f.key: f for f in next(s for s in form.sections if s.name == "game").fields}
    game["chapter_turns"].value = 25
    next(r for r in form.planner.roles if r.stage == "actor").values["thinking"] = "medium"
    next(r for r in form.planner.roles if r.stage == "outcome").values["max_tokens"] = 9000
    save_form(paths, form)
    text = paths.config.read_text(encoding="utf-8")
    assert "chapter_turns = 25" in text and "# NPC memory in the actor prompt." in text
    s = load_settings(paths)
    assert s.game.chapter_turns == 25 and s.planner is not None
    assert s.planner.roles["actor"]["thinking"] == "medium"
    assert s.planner.roles["outcome"]["max_tokens"] == 9000


def test_a_key_never_leaves_and_survives_a_save(paths):
    config_at(
        paths,
        '[models.local]\nbase_url = "http://x/v1"\nmodel = "m"\napi_key = "sk-secret"\n'
        '[planner]\nuse = "local"\n',
    )
    form = read_form(paths)
    assert "sk-secret" not in form.model_dump_json()
    key = next(f for f in form.models[0].fields if f.key == "api_key")
    assert key.is_set and key.value is None
    form.models[0].name = "renamed"  # a renamed model keeps its key
    form.planner.fields[0].value = "renamed"
    save_form(paths, form)
    assert 'api_key = "sk-secret"' in paths.config.read_text(encoding="utf-8")
    assert "[models.renamed]" in paths.config.read_text(encoding="utf-8")

    form = read_form(paths)
    next(f for f in form.models[0].fields if f.key == "api_key").value = ""  # removed
    save_form(paths, form)
    assert "sk-secret" not in paths.config.read_text(encoding="utf-8")


def test_settings_that_cannot_be_used_are_refused_and_the_file_kept(paths):
    config_at(paths, "[game]\nchapter_turns = 10\n")
    form = read_form(paths)
    next(f for f in form.sections[0].fields if f.key == "mode").value = "freeform"
    with pytest.raises(SettingsError, match="mode"):
        save_form(paths, form)
    form = read_form(paths)
    form.planner.fields[0].value = "nowhere"  # use names no model
    with pytest.raises(SettingsError, match="nowhere"):
        save_form(paths, form)
    assert paths.config.read_text(encoding="utf-8") == "[game]\nchapter_turns = 10\n"


def test_the_settings_api(client, paths):
    form = client.get("/api/settings").json()
    assert form["path"].endswith("tavern.toml") and form["planner"]["roles"]
    next(f for f in form["sections"][0]["fields"] if f["key"] == "undo_turns")["value"] = 5
    assert client.put("/api/settings", json=form).status_code == 200
    assert "undo_turns = 5" in paths.config.read_text(encoding="utf-8")
    next(f for f in form["sections"][0]["fields"] if f["key"] == "undo_turns")["value"] = "x"
    r = client.put("/api/settings", json=form)
    assert r.status_code == 400 and "undo_turns" in r.json()["detail"]


def test_the_settings_move_into_the_data_folder_once(tmp_path):
    old, new = tmp_path / "tavern.toml", tmp_path / "data" / "tavern.toml"
    old.write_text("[game]\nchapter_turns = 7\n", encoding="utf-8")
    assert move_old_config(old, new)
    assert not old.exists() and "chapter_turns = 7" in new.read_text(encoding="utf-8")
    old.write_text("[game]\n", encoding="utf-8")
    assert not move_old_config(old, new)  # the data folder has its own now
    assert Paths.under(tmp_path).config == new


def test_the_server_address_comes_from_the_environment(paths, monkeypatch):
    config_at(paths, '[server]\nhost = "127.0.0.1"\nport = 8000\n')
    monkeypatch.setenv("TAVERN_HOST", "192.168.1.5")
    monkeypatch.setenv("TAVERN_PORT", "9123")
    server = load_settings(paths).server
    assert (server.host, server.port) == ("192.168.1.5", 9123)
    monkeypatch.setenv("TAVERN_PORT", "eighty")
    with pytest.raises(SettingsError, match="TAVERN_PORT"):
        load_settings(paths)
    monkeypatch.setenv("TAVERN_PORT", "70000")
    with pytest.raises(SettingsError, match="TAVERN_PORT"):
        load_settings(paths)


def test_the_gui_pages_are_served(tmp_path):
    (tmp_path / "index.html").write_text("app")
    paths = replace(Paths.under(tmp_path), frontend=tmp_path)
    with TestClient(create_app(Services.under(paths))) as c:
        for page in ("/", "/cards", "/cards/abc", "/players/kael", "/settings", "/play"):
            r = c.get(page)
            assert (
                r.status_code == 200
                and r.text == "app"
                and r.headers["cache-control"] == "no-cache"
            )
