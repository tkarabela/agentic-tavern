# Agentic Tavern frontend

Vue 3 + TypeScript (Vite, Pinia, Vue Router): four screens, the games (`/`), the cards (`/cards/:id`), the player
characters (`/players/:slug`) and the settings (`/settings`), and the game view (`/play?game=<id>`). FastAPI serves
the built `index.html` for each path and the router picks the page.

## Running

```sh
npm ci                  # once, and after package.json changes
npm run build           # into dist/, which `uv run agentic-tavern` serves at /
npm run dev             # or: hot-reloading dev server on :5173; run `uv run agentic-tavern` alongside it
```

The dev server forwards `/api` to FastAPI on :8000 (or `TAVERN_BACKEND`, e.g.
`TAVERN_BACKEND=http://127.0.0.1:8765 npm run dev`).

## Layout

- `src/api/`: the typed client (`client.ts`), short type names (`types.ts`), the generated `schema.d.ts`.
- `src/stores/`: Pinia stores: `library` (the cards, players and games every screen lists, and the top bar's
  status line), `game` (one open game, kept current by its event stream), `models` (online status of the planner
  and writer).
- `src/pages/`: `HomePage`, `CardsPage`, `PlayersPage`, `SettingsPage`, `PlayPage` (all but the first lazy-loaded);
  `src/router.ts` maps the paths to them, and `App.vue` puts the top bar (`common/TopNav`) over all but the game.
- `src/components/common/`: shared pieces (`LlmCall`, `KvRow`, `ChipList`, `MarkdownText`, `StageDots`, ...).
- `src/components/home/`: `NewGame` (a card prepared for a player, then the game started).
- `src/components/cards/`: `CardEditor` (the raw card, the input) and `CardAnalysis` (what ingestion made of it), with
  one component per analysis tab in `analysis/`.
- `src/components/players/`, `src/components/settings/`: the player form; the settings form (`SettingInput` for one
  key of any kind, `EndpointBox` for a model or a role, `RolesTable` for the stages).
- `src/components/play/`: the game view: chat entries, `StepRow` with one view per step kind in `steps/`
  (`StepData.vue` picks it by the record's `kind`), the state panels in `panels/`.
- `src/lib/`: framework-free helpers with unit tests (Markdown, player profiles, a card's raw form, transcript
  merging, following a job, an image as PNG).
- `src/style.css` is the shared look; `src/app.css` holds small additions.

## Checks

```sh
npm run lint            # ESLint (type-aware rules) + Prettier
npm run typecheck       # vue-tsc
npm run test            # Vitest
npm run gen:api         # regenerate src/api/schema.d.ts from ../openapi.json after an API change
```

`src/api/schema.d.ts` is generated from the backend's `openapi.json`. The backend test `tests/test_openapi.py`
fails when `openapi.json` is stale, and the frontend's `scripts/gen-api.test.ts` fails when `schema.d.ts` no
longer matches `openapi.json`.

## Why TypeScript 5.9, not 7

TypeScript 7 (the native Go port) is the `latest` on npm, but three of our tools still use the JavaScript
compiler API that 7.0 does not provide. Checked 2026-11-06:

- **`vue-tsc` (Volar) 3.3.14**, declared peer `>=5.0.0`. It checks `.vue` files by plugging into TypeScript's
  language service through the JS API. The range allows 7 on paper, but it cannot run on 7.0. TypeScript 7.1's
  content mappers are expected to give it a supported way in (not yet verified).
- **`typescript-eslint` 8.72.1**, declared peer `>=4.8.4 <6.1.0`. The type-aware rules (`strictTypeChecked`)
  need a TypeScript program from the JS API.
- **`openapi-typescript` 7.13.0**, declared peer `^5.x`. It builds `schema.d.ts` with `ts.factory` and the TS
  printer (`dist/lib/ts.mjs`).

We pin `~5.9` rather than 6.0 only because of `openapi-typescript`'s `^5.x` peer; everything else accepts 6.0.

What to watch for:

- **vue-tsc / Volar**: a release that supports TypeScript 7 (content mappers in 7.1).
- **typescript-eslint**: a version whose peer range includes 7.
- **openapi-typescript**: a release that supports TS 6/7. It is only a code generator, so it can also be
  decoupled from the project's compiler, either by running it with its own TypeScript
  (`npx -p typescript@5 -p openapi-typescript openapi-typescript …`) or by switching to a generator that
  does not need the TS API.

To try an upgrade: `npm i -D typescript@7`, then run `npm ls typescript` (it shows peer conflicts),
`npm run typecheck`, `npm run lint` and `npm run gen:api`.
