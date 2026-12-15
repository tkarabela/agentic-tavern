"""The FastAPI app: the JSON API under ``/api`` (described by ``openapi.json``) and the GUI that uses it."""

from importlib.metadata import version
from typing import TYPE_CHECKING

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from agentic_tavern.card_edits import EditRefusedError
from agentic_tavern.errors import TavernError
from agentic_tavern.settings import SettingsError

from . import cards, games, gui, players, runs, settings
from .deps import Services

if TYPE_CHECKING:
    from fastapi.routing import APIRoute


def _operation_id(route: APIRoute) -> str:
    """Name operations after their handler (``get_game``), for readable generated client code."""
    return route.name


async def _tavern_error(_request: Request, exc: Exception) -> JSONResponse:
    status = exc.status_code if isinstance(exc, TavernError) else 500
    body: dict[str, object] = {"detail": str(exc)}
    if isinstance(exc, EditRefusedError):  # TASK-117: what to fix
        body["problems"] = exc.problems
    return JSONResponse(body, status_code=status)


def create_app(services: Services | None = None) -> FastAPI:
    app = FastAPI(
        title="Agentic Tavern",
        version=version("agentic-tavern"),
        generate_unique_id_function=_operation_id,
    )
    services = services or Services.create()
    app.state.services = services
    app.middleware("http")(gui.cache_headers)
    app.add_exception_handler(TavernError, _tavern_error)
    app.add_exception_handler(
        SettingsError, _tavern_error
    )  # unusable settings: a 500 that says why
    for module in (cards, players, runs, games, settings, gui):
        app.include_router(module.router)
    # the GUI build's hashed assets; the directory appears once `npm run build` has run
    app.mount(
        "/assets",
        StaticFiles(directory=services.paths.frontend / "assets", check_dir=False),
        name="assets",
    )
    return app
