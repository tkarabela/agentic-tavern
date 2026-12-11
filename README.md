# Agentic Tavern

🚧 _This is a proof of concept, not quality software (yet, and possibly ever)._ 🚧

## How to run it

```sh
uv sync
npm --prefix frontend ci       # once; needs Node.js
npm --prefix frontend run build
uv run agentic-tavern          # http://127.0.0.1:8000
```

The settings live in `data/tavern.toml` (see `tavern.example.toml`, or the GUI's Settings page): set at least a
`[planner]` model. `data/` holds everything the program writes (the settings, cards, players, games and caches), so
it is the one folder to keep. `TAVERN_HOST` and `TAVERN_PORT` set where it listens.
