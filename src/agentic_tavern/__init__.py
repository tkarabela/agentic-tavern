def main() -> None:
    from .server import serve  # noqa: PLC0415 - keep package import light; the server only needed to serve

    serve()
