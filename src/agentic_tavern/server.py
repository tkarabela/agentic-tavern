"""The ASGI app served by ``agentic-tavern`` (uvicorn ``agentic_tavern.server:app``); built in ``api.app``."""

from typing import TYPE_CHECKING

import uvicorn

from .api.app import create_app

if TYPE_CHECKING:
    import socket

app = create_app()


class Server(uvicorn.Server):
    """uvicorn, ending the open game event streams when it stops: it waits for open connections to close, and
    a stream otherwise never would (Ctrl+C would hang while a game is open in the browser)."""

    async def shutdown(self, sockets: list[socket.socket] | None = None) -> None:
        app.state.services.games.close()
        await super().shutdown(sockets)


def serve() -> None:
    """Serve on the ``[server]`` host and port of tavern.toml."""
    server = app.state.services.settings.get().server
    Server(uvicorn.Config(app, host=server.host, port=server.port)).run()
