from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from agentic_tavern.api.app import create_app
from agentic_tavern.api.deps import Services
from agentic_tavern.settings import Paths


@pytest.fixture
def built_gui(tmp_path, monkeypatch):
    """A stand-in for frontend/dist (`npm run build`)."""
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text('<script src="/assets/index-abc123.js"></script>')
    (tmp_path / "assets" / "index-abc123.js").write_text("console.log(1)")
    return TestClient(create_app(Services.under(replace(Paths.under(tmp_path), frontend=tmp_path))))


def test_pages_are_the_app_and_revalidated_on_every_load(built_gui):
    for path in ("/", "/play"):
        response = built_gui.get(path, params={"game": "x"} if path == "/play" else None)
        assert response.status_code == 200, path
        assert "/assets/index-abc123.js" in response.text
        assert response.headers["cache-control"] == "no-cache", path
        etag = response.headers["etag"]  # an unchanged page then costs only a 304
        assert built_gui.get(path, headers={"If-None-Match": etag}).status_code == 304


def test_the_vue_build_is_served_with_cacheable_hashed_assets(built_gui):
    assert "/assets/index-abc123.js" in built_gui.get("/").text
    asset = built_gui.get("/assets/index-abc123.js")
    assert asset.status_code == 200
    assert asset.headers["cache-control"] == "public, max-age=31536000, immutable"
    missing = built_gui.get("/assets/index-old.js")
    assert missing.status_code == 404 and "immutable" not in missing.headers.get(
        "cache-control", ""
    )


def test_an_unbuilt_gui_says_how_to_build_it(tmp_path):
    paths = replace(Paths.under(tmp_path), frontend=tmp_path / "missing")
    response = TestClient(create_app(Services.under(paths))).get("/")
    assert response.status_code == 503 and "npm --prefix frontend run build" in response.text
