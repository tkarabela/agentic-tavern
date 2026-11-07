import os


def main() -> None:
    import uvicorn

    host = os.environ.get("TAVERN_HOST", "127.0.0.1")
    port = int(os.environ.get("TAVERN_PORT", "8000"))
    print(f"Agentic Tavern ingestion inspector: http://{host}:{port}")
    uvicorn.run("agentic_tavern.server:app", host=host, port=port)
