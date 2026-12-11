"""The GUI: the Vue app built into ``Paths.frontend`` (``npm run build`` in ``frontend/``).

Its pages (``/``: the games, ``/cards``, ``/players``, ``/settings``, each with its own sub-pages, and
``/play?game=<id>``: a game; TASK-104.6) are one ``index.html``; the router picks the page.
The build's assets (``/assets``) have content-hashed names, so browsers may cache them for good, while
``index.html`` is revalidated on every load: after an upgrade the browser asks for the page again and gets the new
asset names, so it never runs an outdated GUI against a newer API.
"""

from http import HTTPStatus
from typing import TYPE_CHECKING

from fastapi import APIRouter, Request, Response
from fastapi.responses import FileResponse, HTMLResponse

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

PAGES = ("/", "/play", "/cards", "/players", "/settings")
SECTIONS = ("/cards/", "/players/")  # a card's or a player's own page


def is_page(path: str) -> bool:
    return path in PAGES or path.startswith(SECTIONS)


router = APIRouter(include_in_schema=False)


async def cache_headers(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    """Middleware: hashed assets are cached for good, pages revalidated on every load (a cheap 304 if unchanged)."""
    response = await call_next(request)
    path = request.url.path
    if path.startswith("/assets/") and response.status_code == HTTPStatus.OK:
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
    elif is_page(path):
        response.headers["Cache-Control"] = "no-cache"
    return response


_NOT_BUILT = """<!doctype html><meta charset="utf-8"><title>Agentic Tavern</title>
<body style="font: 15px/1.6 system-ui, sans-serif; max-width: 42em; margin: 3em auto; padding: 0 1em">
<h1>The GUI is not built yet</h1>
<p>Build it once (Node.js required), then reload this page:</p>
<pre>npm --prefix frontend ci
npm --prefix frontend run build</pre>
<p>Or run <code>npm --prefix frontend run dev</code> and open <a href="http://localhost:5173">localhost:5173</a>.</p>
</body>"""


def _app_page(request: Request) -> Response:
    page = request.app.state.services.paths.frontend / "index.html"
    if not page.is_file():
        return HTMLResponse(_NOT_BUILT, status_code=HTTPStatus.SERVICE_UNAVAILABLE)
    response = FileResponse(page, media_type="text/html", stat_result=page.stat())
    etag = response.headers["etag"]
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=HTTPStatus.NOT_MODIFIED, headers={"etag": etag})
    return response


for _path in PAGES:
    router.add_api_route(_path, _app_page, methods=["GET"], response_model=None)
for _section in SECTIONS:
    router.add_api_route(_section + "{rest:path}", _app_page, methods=["GET"], response_model=None)
