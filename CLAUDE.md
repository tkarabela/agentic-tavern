# CLAUDE.md

## Before every commit

Run all of these and make sure they pass cleanly (zero errors) before committing:

```sh
uv run ruff format .
uv run ruff check .
uv run pyrefly check
uv run pytest -q
```

Ruff runs with `select = ["ALL"]` and Pyrefly checks `src/` and `tests/`; config lives in `pyproject.toml`.
Fix the reported issues rather than silencing them. When a `# noqa` or `# pyrefly: ignore[...]` is truly needed,
add a short reason next to it.
