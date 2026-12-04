"""The ASGI app served by ``agentic-tavern`` (uvicorn ``agentic_tavern.server:app``); built in ``api.app``."""

import sys
from typing import TYPE_CHECKING

import uvicorn

from . import nlp
from .api.app import create_app

if TYPE_CHECKING:
    import socket

    from .settings import Settings

app = create_app()


class Server(uvicorn.Server):
    """uvicorn, ending the open game event streams when it stops: it waits for open connections to close, and
    a stream otherwise never would (Ctrl+C would hang while a game is open in the browser)."""

    async def shutdown(self, sockets: list[socket.socket] | None = None) -> None:
        app.state.services.games.close()
        await super().shutdown(sockets)


def fetch_embedding_model(settings: Settings) -> None:
    """When the settings use the embedding model (``[memory] recall`` or ``[facts] asked = "similarity"``), make sure
    it is downloaded before the server starts (TASK-009): the first time, it waits for the 2.4 GB with the progress
    shown, and exits with the reason if the download fails."""
    mem = settings.memory
    if not (mem.recalls or settings.facts.asked == "similarity"):
        return
    try:
        nlp.ensure_model(mem.embed_model, offline=True)
    except Exception:  # noqa: BLE001 - not in the cache, or a cache that cannot be read: download it
        print(  # noqa: T201 - before the server's logging starts
            f"agentic-tavern: downloading the embedding model {mem.embed_model} for [memory] recall "
            "(2.4 GB, once)...",
            file=sys.stderr,
            flush=True,
        )
        try:
            nlp.ensure_model(mem.embed_model)
        except Exception as e:  # noqa: BLE001 - any failure stops the start, with its reason
            sys.exit(
                f"agentic-tavern: the embedding model {mem.embed_model} could not be downloaded ({e}). "
                'Try again, or set [memory] recall = "recent" in tavern.toml to play without recall.'
            )


def serve() -> None:
    """Serve on the ``[server]`` host and port of tavern.toml, once the embedding model is there."""
    settings = app.state.services.settings.get()
    fetch_embedding_model(settings)
    server = settings.server
    Server(uvicorn.Config(app, host=server.host, port=server.port)).run()
