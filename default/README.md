# Default cards and players

What ships with Agentic Tavern: six original character cards (`cards/`) and six player personas with portraits
(`players/`). They double as test data, so together they cover the kinds of card the engine has to handle. On the
first start the app copies them into the user's data folder (`data/cards/`, `data/players/`), which is never filled
again once it exists. The wheel carries this folder as `agentic_tavern/default`.

Lorebooks (`character_book`) are deliberately left out of this set.

## Overview

| Card | Genre | Cast | Words | Greetings | Rating | Spec |
|---|---|---|---|---|---|---|
| Thistle | Medieval fantasy | 1 | ~140 | 1 | SFW | V2 |
| The Quiet House | Victorian gothic | 1 (+ maid) | ~590 | 1 | SFW | **V1** |
| The Orison | Sci-fi thriller | Narrator + AI + crew | ~1000 | 2 | SFW | V2 |
| Katya & Gennady | Cold War spy parody | 2 | ~1180 | 3 | SFW | V2 |
| SOLSTICE | K-pop comedy/drama | 5 | ~1380 | 4 | SFW | V2 |
| Leo Marrin | 1920s noir | 1 + NPCs | ~1920 | 1 | **NSFW** | V2 |

Word counts cover every prompt-facing field, greetings included. They span roughly 500 to 2000 words, the range of
typical community cards. Thistle sits deliberately below that range.

## Cards

### Thistle
An exiled fae debt-collector, about 10 cm tall, who decides the player owes her.
- **Physical scale.** She can't open doors or lift a mug, but she can be held, pocketed or lost in a crowd. This tests
  whether narration keeps a non-human-sized body consistent.
- **Thin input.** The card has only a description and a first message, which tests how the engine fills gaps when a
  card says very little.

### The Quiet House (Adelaide Thorne)
A Victorian widow and fraudulent medium meets her first real ghost: the player.
- **Legacy format.** It's saved as `chara_card_v1` (flat JSON, no `data` wrapper), with a W++ bracket-style
  description and `<BOT>`/`<USER>` macros instead of `{{char}}`/`{{user}}`.
- **Inverted player agency.** The player is a ghost who can act only through small effects, and the character
  perceives them only imperfectly. This tests that the engine doesn't let the player simply touch, carry or talk to
  people.

### The Orison
A salvage crew boards a silent colony ship whose lonely AI is still running and lying to them.
- **Narrator/world card.** `{{char}}` is the setting and its narrator, not a person, and voices several characters,
  including a robot that talks in single words.
- **Card-level prompt fields.** `system_prompt` sets the narrator role. `post_history_instructions` requires a
  status line on every reply. `depth_prompt` (stored in `extensions.depth_prompt`) keeps the hidden truth in front of
  the model.
- No `mes_example`.

### Katya & Gennady
A Soviet honey-trap agent and her gentle giant of a bodyguard target the player at a Riviera casino.
- **Two characters on one card**, each with a distinct voice.
- **Multilingual dialogue.** Gennady speaks only Russian, in Cyrillic. Katya mistranslates him on purpose, so the
  Russian must stay untranslated in narration, including when the game is played in another language.
- **Multiple greetings** (3), plus `mes_example` with several `<START>` blocks.

### SOLSTICE
A broke, last-chance K-pop girl group from Busan, with the player as their new manager.
- **Ensemble cast** of five members, each with a distinct voice and private worry. Tests tracking many characters in
  one card and one reply. One member mixes in Japanese.
- **Greetings that set the mood.** The four openings are deliberately different in tone: comedy, drama, chaos and
  heartfelt.
- Pairs with the persona Alex Park, the new manager.

### Leo Marrin
A hard-boiled 1927 private eye who secretly owes money to the mob boss his case leads to.
- **Pre-planned arc.** `scenario` lays out a six-day plot with conditional branches that depend on how honest the
  player has been.
- **Forced point of view.** `system_prompt` and `post_history_instructions` require first-person past-tense narration,
  against the engine's default voice.
- **Adult rating.** It's the one NSFW card: violence, prostitution, alcoholism and explicit content allowed.
- The longest card in the set, with many named NPCs and locations.

## Field coverage

| Field | Used by |
|---|---|
| `personality` | all except Thistle and The Orison |
| `scenario` | all except Thistle |
| `alternate_greetings` | The Orison, Katya & Gennady, SOLSTICE |
| `mes_example` | The Quiet House, Katya & Gennady, SOLSTICE, Leo Marrin |
| `system_prompt` | The Orison, Leo Marrin |
| `post_history_instructions` | The Orison, Leo Marrin |
| `extensions.depth_prompt` | The Orison |
| `creator_notes`, `tags` | all V2 cards except Thistle (tags only) |
| `<BOT>` / `<USER>` macros | The Quiet House |

## Player personas

Personas are in `players/`, each a `PlayerProfile` (`<slug>.json`) with a portrait (`<slug>.png`). Pairings are
suggestions; any persona works with any card.

| Persona | Pronouns | Fits |
|---|---|---|
| Kael (`kael`) | he/him | Thistle, Leo Marrin, The Quiet House |
| Mira (`mira`) | she/her | Thistle, The Orison, The Quiet House |
| Evelyn Hart (`evelyn-hart`) | she/her | Leo Marrin |
| Tobias Wren (`tobias-wren`) | he/him | Katya & Gennady |
| Alex Park (`alex-park`) | he/him | SOLSTICE |
| Ines Okafor (`ines-okafor`) | she/her | The Orison |

All names, places, organisations and songs in these cards are fictional.
