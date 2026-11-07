from fastapi.testclient import TestClient

from agentic_tavern.server import app


def test_gui_assets_are_revalidated_on_every_load():
    client = TestClient(app)
    for path in ("/", "/play", "/static/play.js", "/static/common.js", "/static/style.css"):
        response = client.get(path)
        assert response.status_code == 200, path
        assert response.headers["cache-control"] == "no-cache", path
        if path.startswith("/static/"):  # unchanged files then cost only a 304
            etag = response.headers["etag"]
            assert client.get(path, headers={"If-None-Match": etag}).status_code == 304


def test_pages_reference_content_hashed_assets():
    import re

    client = TestClient(app)
    html = client.get("/play").text
    urls = re.findall(r"/static/[\w./-]+\.(?:js|css)\?v=[0-9a-f]{10}", html)
    assert {u.split("?")[0] for u in urls} == {
        "/static/style.css",
        "/static/common.js",
        "/static/play.js",
    }
    for url in urls:  # the versioned URL serves the file itself
        assert client.get(url).status_code == 200
