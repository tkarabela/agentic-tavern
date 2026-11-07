# CLAUDE.md

## Before every commit

Run all of these and make sure they pass cleanly (zero errors) before committing:

```sh
uv run ruff format .
uv run ruff check .
uv run pyrefly check
uv run pytest -q
```

For changes under `frontend/`, also run (from `frontend/`; `npm ci` first if `node_modules` is missing):

```sh
npm run format
npm run lint
npm run typecheck
npm run test
```

After any change to the HTTP API (routes, `api/schemas.py`, or models that appear in responses), regenerate
the committed spec with `uv run python -m agentic_tavern.api.openapi`, then the frontend's types with
`npm run gen:api` in `frontend/`. `tests/test_openapi.py` and `frontend/scripts/gen-api.test.ts` fail while either
is stale.

Ruff runs with `select = ["ALL"]` and Pyrefly checks `src/` and `tests/`; config lives in `pyproject.toml`.
Fix the reported issues rather than silencing them. When a `# noqa` or `# pyrefly: ignore[...]` is truly needed,
add a short reason next to it.
