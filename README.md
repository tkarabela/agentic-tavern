# Agentic Tavern

An experimental LLM harness for interactive fiction/roleplaying.
Unlike a traditional chat-based harness, its source of truth is not prose:
instead it keeps rich hidden state which the prose only manipulates and presents.
In theory, this gives it much stronger continuity, ability to handle overall
story structure, and ability to play long games with moderate, fixed LLM context size
(eg. 32k tokens).

In practice (as of 0.6.x), it somewhat works. It plans the story based on both player
and the card on game start; continuity and short-term direction is
pretty good. Occasionally it fails to interpret the prose fully, leading to state
drift, and sometimes the characters are a bit stubborn. It is also very
token-heavy (each turn needs to make several calls in sequence, taking 1-3 minutes;
expect 15-20x token load compared to a simple chat, with worse cache hit ratio).

Agentic Tavern supports standard Character Card V1/V2 cards (a few are included);
lorebooks and multi-card games are currently not supported. The engine expects
the cards and gameplay to be predominantly in English; long runs of non-English text will interfere
with its code checks.

Recommended combination of models:

- **DeepSeek V4.1 Flash** as the default "planner" model
- **Gemma 4 31B** as the "writer" model and for creative "planner" stages (actor, director, arc_planner)
- **Qwen3 Embedding 0.6B** for the memory model

In my testing, fine-tuned models didn't really make for a better "writer", likely due to the unusual
way prose is generated here. However, using DeepSeek for everything definitely degrades the writing
quality (IMHO), so a different model for the creative stages is recommended. I found Gemma 4 31B
to give the best quality among models runnable with 32GB VRAM.

A local-only configuration is possible, but it makes the game turns take very long and local models
are not as good at bookkeeping as DeepSeek V4.1 Flash; a chat-based harness is a better experience
at that point. Agentic Tavern includes an experimental "chat" mode (in addition to the default "staged" mode),
intended to bring the continuity/story structure improvements to a light-weight, prose-oriented game,
but this is not realized yet.

![Agentic Tavern - game interface](static/screenshot-1.png)

![Agentic Tavern - card analysis](static/screenshot-2.png)

## How to run it

Initial setup:

```sh
uv sync
npm --prefix frontend ci       # once; needs Node.js
npm --prefix frontend run build
mkdir -p data && cp tavern.example.toml data/tavern.toml
```

Please edit `data/tavern.toml` and set up the "cloud" model (and possibly the "local-writer" model, too).
The embedding model is enabled by default and will be downloaded on first start (about 2 GB, CPU-only inference).

```sh
uv run agentic-tavern          # http://127.0.0.1:8000
```
