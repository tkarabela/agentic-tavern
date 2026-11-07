import os


def main() -> None:
    import uvicorn  # noqa: PLC0415 - keep package import light; uvicorn only needed to serve

    host = os.environ.get("TAVERN_HOST", "127.0.0.1")
    port = int(os.environ.get("TAVERN_PORT", "8000"))
    uvicorn.run("agentic_tavern.server:app", host=host, port=port)
