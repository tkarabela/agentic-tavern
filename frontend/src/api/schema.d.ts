// Generated from ../openapi.json by `npm run gen:api` (scripts/gen-api.ts). Do not edit.

export interface paths {
  "/api/cards": {
    parameters: {
      query?: never;
      header?: never;
      path?: never;
      cookie?: never;
    };
    /** List Cards */
    get: operations["list_cards"];
    put?: never;
    /**
     * Create Card
     * @description A new card from its JSON (from scratch, a name is all it needs), saved as a ``.json`` card.
     */
    post: operations["create_card"];
    delete?: never;
    options?: never;
    head?: never;
    patch?: never;
    trace?: never;
  };
  "/api/cards/import": {
    parameters: {
      query?: never;
      header?: never;
      path?: never;
      cookie?: never;
    };
    get?: never;
    put?: never;
    /**
     * Import Card
     * @description Add a card file (a ``.png`` or ``.json`` character card): the request body is the file, ``name`` its name.
     */
    post: operations["import_card"];
    delete?: never;
    options?: never;
    head?: never;
    patch?: never;
    trace?: never;
  };
  "/api/cards/{card_id}": {
    parameters: {
      query?: never;
      header?: never;
      path?: never;
      cookie?: never;
    };
    /** Get Card */
    get: operations["get_card"];
    put?: never;
    post?: never;
    /**
     * Delete Card
     * @description Delete the card's file. Games started from it keep their own copy.
     */
    delete: operations["delete_card"];
    options?: never;
    head?: never;
    patch?: never;
    trace?: never;
  };
  "/api/cards/{card_id}/analysis": {
    parameters: {
      query?: never;
      header?: never;
      path?: never;
      cookie?: never;
    };
    /**
     * Get Card Analysis
     * @description Ingestion's step 1 of the card (its analysis and characters, read from the card alone) as cached, or as edited
     *     (TASK-117.1); a 404 while the card has not been analysed.
     */
    get: operations["get_card_analysis"];
    /**
     * Put Card Analysis
     * @description TASK-117.1: save the card's step 1 as edited, checked by ingestion's own checks (refused for the problems the
     *     edit brings). It is kept across prompt versions, until its edits are discarded. The card's step 2 entries, built
     *     on the step 1 it replaces, are removed.
     */
    put: operations["put_card_analysis"];
    post?: never;
    delete?: never;
    options?: never;
    head?: never;
    patch?: never;
    trace?: never;
  };
  "/api/cards/{card_id}/analysis/edits": {
    parameters: {
      query?: never;
      header?: never;
      path?: never;
      cookie?: never;
    };
    get?: never;
    put?: never;
    post?: never;
    /**
     * Discard Card Analysis Edits
     * @description TASK-117.1: drop the card's edited step 1: ingestion's is used again (or made again, at the next
     *     preparation). The card's step 2 entries built on the edited one are removed.
     */
    delete: operations["discard_card_analysis_edits"];
    options?: never;
    head?: never;
    patch?: never;
    trace?: never;
  };
  "/api/cards/{card_id}/avatar": {
    parameters: {
      query?: never;
      header?: never;
      path?: never;
      cookie?: never;
    };
    /** Get Card Avatar */
    get: operations["get_card_avatar"];
    put?: never;
    post?: never;
    delete?: never;
    options?: never;
    head?: never;
    patch?: never;
    trace?: never;
  };
  "/api/cards/{card_id}/download": {
    parameters: {
      query?: never;
      header?: never;
      path?: never;
      cookie?: never;
    };
    /**
     * Download Card
     * @description The card as a file to save: a PNG card (a card without an image gets a plain one) or its JSON.
     */
    get: operations["download_card"];
    put?: never;
    post?: never;
    delete?: never;
    options?: never;
    head?: never;
    patch?: never;
    trace?: never;
  };
  "/api/cards/{card_id}/image": {
    parameters: {
      query?: never;
      header?: never;
      path?: never;
      cookie?: never;
    };
    get?: never;
    /**
     * Put Card Image
     * @description Set the card's image (a PNG; the GUI converts other images). A ``.json`` card becomes a ``.png`` card.
     */
    put: operations["put_card_image"];
    post?: never;
    delete?: never;
    options?: never;
    head?: never;
    patch?: never;
    trace?: never;
  };
  "/api/cards/{card_id}/prepared": {
    parameters: {
      query?: never;
      header?: never;
      path?: never;
      cookie?: never;
    };
    /**
     * List Prepared
     * @description The card's step 2 as cached, per player and opening, newest first.
     */
    get: operations["list_prepared"];
    put?: never;
    post?: never;
    delete?: never;
    options?: never;
    head?: never;
    patch?: never;
    trace?: never;
  };
  "/api/cards/{card_id}/prepared/{player_key}/{greeting}": {
    parameters: {
      query?: never;
      header?: never;
      path?: never;
      cookie?: never;
    };
    /**
     * Get Prepared
     * @description The card as prepared for a player (by the key ``list_prepared`` gives) and an opening.
     */
    get: operations["get_prepared"];
    /**
     * Put Prepared
     * @description TASK-117.2: save the card as prepared for a player and an opening with its player's integration, opening scene,
     *     threads, arc and seed events edited, checked by ingestion's own checks (refused for the problems the edit
     *     brings). It is used until the card's step 1 changes or its edits are discarded.
     */
    put: operations["put_prepared"];
    post?: never;
    delete?: never;
    options?: never;
    head?: never;
    patch?: never;
    trace?: never;
  };
  "/api/cards/{card_id}/prepared/{player_key}/{greeting}/edits": {
    parameters: {
      query?: never;
      header?: never;
      path?: never;
      cookie?: never;
    };
    get?: never;
    put?: never;
    post?: never;
    /**
     * Discard Prepared Edits
     * @description TASK-117.2: drop the edits of the card as prepared for a player and an opening: the preparation they were made
     *     on is used again.
     */
    delete: operations["discard_prepared_edits"];
    options?: never;
    head?: never;
    patch?: never;
    trace?: never;
  };
  "/api/cards/{card_id}/raw": {
    parameters: {
      query?: never;
      header?: never;
      path?: never;
      cookie?: never;
    };
    /**
     * Get Card Raw
     * @description The card's JSON as its file holds it, in the V2 shape (``spec``, ``spec_version``, ``data``): every field,
     *     those the engine does not read included.
     */
    get: operations["get_card_raw"];
    /**
     * Put Card Raw
     * @description Save the edited card over its file (a PNG card keeps its image). The card's id changes with its content, so
     *     it is analysed again before its next game; games already started keep their own copy.
     */
    put: operations["put_card_raw"];
    post?: never;
    delete?: never;
    options?: never;
    head?: never;
    patch?: never;
    trace?: never;
  };
  "/api/games": {
    parameters: {
      query?: never;
      header?: never;
      path?: never;
      cookie?: never;
    };
    /** List Games */
    get: operations["list_games"];
    put?: never;
    /** Create Game */
    post: operations["create_game"];
    delete?: never;
    options?: never;
    head?: never;
    patch?: never;
    trace?: never;
  };
  "/api/games/commands": {
    parameters: {
      query?: never;
      header?: never;
      path?: never;
      cookie?: never;
    };
    /**
     * List Commands
     * @description TASK-116.1: the slash commands a staged game takes.
     */
    get: operations["list_commands"];
    put?: never;
    post?: never;
    delete?: never;
    options?: never;
    head?: never;
    patch?: never;
    trace?: never;
  };
  "/api/games/{game_id}": {
    parameters: {
      query?: never;
      header?: never;
      path?: never;
      cookie?: never;
    };
    /**
     * Get Game
     * @description The game's state, with the transcript entries changed since ``since`` (everything after an epoch change).
     */
    get: operations["get_game"];
    put?: never;
    post?: never;
    delete?: never;
    options?: never;
    head?: never;
    patch?: never;
    trace?: never;
  };
  "/api/games/{game_id}/book": {
    parameters: {
      query?: never;
      header?: never;
      path?: never;
      cookie?: never;
    };
    /**
     * Get Book
     * @description TASK-048.7: a chat game's book: its entries (deleted ones too, flagged), who the keeper last saw in the
     *     scene, and the core block of the last request.
     */
    get: operations["get_book"];
    put?: never;
    post?: never;
    delete?: never;
    options?: never;
    head?: never;
    patch?: never;
    trace?: never;
  };
  "/api/games/{game_id}/book/{entry_id}": {
    parameters: {
      query?: never;
      header?: never;
      path?: never;
      cookie?: never;
    };
    get?: never;
    put?: never;
    post?: never;
    delete?: never;
    options?: never;
    head?: never;
    /**
     * Edit Book Entry
     * @description TASK-048.7: change an entry of the book: its text (which locks it against the keeper), or a flag.
     */
    patch: operations["edit_book_entry"];
    trace?: never;
  };
  "/api/games/{game_id}/cancel": {
    parameters: {
      query?: never;
      header?: never;
      path?: never;
      cookie?: never;
    };
    get?: never;
    put?: never;
    /**
     * Cancel Action
     * @description TASK-104.2: stop the action running on the game (a turn, a chapter choice, a reroll, the opening, Make actor).
     *     Its model call in flight is closed and the game goes back to where it was before it; a cancelled opening can be
     *     retried. The event stream shows it done.
     */
    post: operations["cancel_action"];
    delete?: never;
    options?: never;
    head?: never;
    patch?: never;
    trace?: never;
  };
  "/api/games/{game_id}/chapter": {
    parameters: {
      query?: never;
      header?: never;
      path?: never;
      cookie?: never;
    };
    get?: never;
    put?: never;
    /** Chapter Choice */
    post: operations["chapter_choice"];
    delete?: never;
    options?: never;
    head?: never;
    patch?: never;
    trace?: never;
  };
  "/api/games/{game_id}/characters/{character_id}/make-actor": {
    parameters: {
      query?: never;
      header?: never;
      path?: never;
      cookie?: never;
    };
    get?: never;
    put?: never;
    /**
     * Make Actor
     * @description Give a person introduced in play an actor of their own, built like a card character's (record, view of the
     *     player, backstory events); the brief is canon. Runs in the background, recorded as a step.
     */
    post: operations["make_actor"];
    delete?: never;
    options?: never;
    head?: never;
    patch?: never;
    trace?: never;
  };
  "/api/games/{game_id}/command": {
    parameters: {
      query?: never;
      header?: never;
      path?: never;
      cookie?: never;
    };
    get?: never;
    put?: never;
    /**
     * Run Command
     * @description TASK-116.1: a slash command in a staged game (``GET /api/games/commands`` lists them), carried out as named,
     *     never played as a turn: 400 for an unknown one or one used wrongly, 409 for a chat game or the wrong moment.
     */
    post: operations["run_command"];
    delete?: never;
    options?: never;
    head?: never;
    patch?: never;
    trace?: never;
  };
  "/api/games/{game_id}/download": {
    parameters: {
      query?: never;
      header?: never;
      path?: never;
      cookie?: never;
    };
    /**
     * Download Game
     * @description TASK-104.4: the story as a file to save: Markdown (``md``) or a SillyTavern chat (``jsonl``).
     */
    get: operations["download_game"];
    put?: never;
    post?: never;
    delete?: never;
    options?: never;
    head?: never;
    patch?: never;
    trace?: never;
  };
  "/api/games/{game_id}/entries/{entry_id}/calls": {
    parameters: {
      query?: never;
      header?: never;
      path?: never;
      cookie?: never;
    };
    /**
     * Step Calls
     * @description The LLM calls of a step entry, prompts and responses included (its ``StepView`` only counts them).
     */
    get: operations["step_calls"];
    put?: never;
    post?: never;
    delete?: never;
    options?: never;
    head?: never;
    patch?: never;
    trace?: never;
  };
  "/api/games/{game_id}/entries/{entry_id}/data": {
    parameters: {
      query?: never;
      header?: never;
      path?: never;
      cookie?: never;
    };
    /**
     * Step Record
     * @description TASK-066: a step entry's whole record (its ``StepView`` leaves it out once the step is read from a save).
     */
    get: operations["step_record"];
    put?: never;
    post?: never;
    delete?: never;
    options?: never;
    head?: never;
    patch?: never;
    trace?: never;
  };
  "/api/games/{game_id}/entries/{entry_id}/edit": {
    parameters: {
      query?: never;
      header?: never;
      path?: never;
      cookie?: never;
    };
    get?: never;
    put?: never;
    /**
     * Edit Entry
     * @description Rewrite a message of a chat game, the player's or the writer's: later turns are built on the new text.
     */
    post: operations["edit_entry"];
    delete?: never;
    options?: never;
    head?: never;
    patch?: never;
    trace?: never;
  };
  "/api/games/{game_id}/events": {
    parameters: {
      query?: never;
      header?: never;
      path?: never;
      cookie?: never;
    };
    /**
     * Game Events
     * @description The game as it changes: an event per change, each a ``GameView`` of what changed since the previous one.
     *
     *     The first event answers ``since`` and ``epoch`` as ``GET /api/games/{game_id}`` would; a client that
     *     reconnects passes the last event's ``seq`` and ``epoch``. ``world`` is left out while it has not changed.
     *     The stream ends when the server stops.
     */
    get: operations["game_events"];
    put?: never;
    post?: never;
    delete?: never;
    options?: never;
    head?: never;
    patch?: never;
    trace?: never;
  };
  "/api/games/{game_id}/facts": {
    parameters: {
      query?: never;
      header?: never;
      path?: never;
      cookie?: never;
    };
    /**
     * Game Facts
     * @description TASK-056: the fact store's views: what holds now, what each character holds (stale versions included), who
     *     holds an old version, and what the checks refused.
     */
    get: operations["game_facts"];
    put?: never;
    post?: never;
    delete?: never;
    options?: never;
    head?: never;
    patch?: never;
    trace?: never;
  };
  "/api/games/{game_id}/fork": {
    parameters: {
      query?: never;
      header?: never;
      path?: never;
      cookie?: never;
    };
    get?: never;
    put?: never;
    /** Fork Game */
    post: operations["fork_game"];
    delete?: never;
    options?: never;
    head?: never;
    patch?: never;
    trace?: never;
  };
  "/api/games/{game_id}/gauges/{gauge_id}": {
    parameters: {
      query?: never;
      header?: never;
      path?: never;
      cookie?: never;
    };
    get?: never;
    put?: never;
    /**
     * Edit Gauge
     * @description Set one of the card's gauges (the status line's numbers) to a value, or remove it (no value). It goes through
     *     the gauges' one write path, clamped to the range and logged; the next reply's status line shows it.
     */
    post: operations["edit_gauge"];
    delete?: never;
    options?: never;
    head?: never;
    patch?: never;
    trace?: never;
  };
  "/api/games/{game_id}/portrait": {
    parameters: {
      query?: never;
      header?: never;
      path?: never;
      cookie?: never;
    };
    /**
     * Get Game Portrait
     * @description The player's portrait as it was when the game started.
     */
    get: operations["get_game_portrait"];
    put?: never;
    post?: never;
    delete?: never;
    options?: never;
    head?: never;
    patch?: never;
    trace?: never;
  };
  "/api/games/{game_id}/reroll": {
    parameters: {
      query?: never;
      header?: never;
      path?: never;
      cookie?: never;
    };
    get?: never;
    put?: never;
    /**
     * Reroll
     * @description Swipe: run the latest turn again from its pre-turn snapshot, keeping the current outcome as a variant.
     */
    post: operations["reroll"];
    delete?: never;
    options?: never;
    head?: never;
    patch?: never;
    trace?: never;
  };
  "/api/games/{game_id}/retry-start": {
    parameters: {
      query?: never;
      header?: never;
      path?: never;
      cookie?: never;
    };
    get?: never;
    put?: never;
    /**
     * Retry Start
     * @description Write the opening again after it failed (e.g. bad credentials, since fixed): the game starts over cleanly.
     */
    post: operations["retry_start"];
    delete?: never;
    options?: never;
    head?: never;
    patch?: never;
    trace?: never;
  };
  "/api/games/{game_id}/swipe": {
    parameters: {
      query?: never;
      header?: never;
      path?: never;
      cookie?: never;
    };
    get?: never;
    put?: never;
    /**
     * Swipe
     * @description Switch the latest turn to another of its variants; the chosen one becomes the canonical state.
     */
    post: operations["swipe"];
    delete?: never;
    options?: never;
    head?: never;
    patch?: never;
    trace?: never;
  };
  "/api/games/{game_id}/turn": {
    parameters: {
      query?: never;
      header?: never;
      path?: never;
      cookie?: never;
    };
    get?: never;
    put?: never;
    /** Take Turn */
    post: operations["take_turn"];
    delete?: never;
    options?: never;
    head?: never;
    patch?: never;
    trace?: never;
  };
  "/api/games/{game_id}/undo": {
    parameters: {
      query?: never;
      header?: never;
      path?: never;
      cookie?: never;
    };
    get?: never;
    put?: never;
    /** Undo */
    post: operations["undo"];
    delete?: never;
    options?: never;
    head?: never;
    patch?: never;
    trace?: never;
  };
  "/api/games/{game_id}/usage": {
    parameters: {
      query?: never;
      header?: never;
      path?: never;
      cookie?: never;
    };
    /**
     * Game Usage
     * @description TASK-050: the game's token usage, every attempt of its steps as it stands, totalled per stage and per model.
     */
    get: operations["game_usage"];
    put?: never;
    post?: never;
    delete?: never;
    options?: never;
    head?: never;
    patch?: never;
    trace?: never;
  };
  "/api/ingest": {
    parameters: {
      query?: never;
      header?: never;
      path?: never;
      cookie?: never;
    };
    get?: never;
    put?: never;
    /** Start Ingest */
    post: operations["start_ingest"];
    delete?: never;
    options?: never;
    head?: never;
    patch?: never;
    trace?: never;
  };
  "/api/jobs/{job_id}": {
    parameters: {
      query?: never;
      header?: never;
      path?: never;
      cookie?: never;
    };
    /** Get Job */
    get: operations["get_job"];
    put?: never;
    post?: never;
    delete?: never;
    options?: never;
    head?: never;
    patch?: never;
    trace?: never;
  };
  "/api/jobs/{job_id}/cancel": {
    parameters: {
      query?: never;
      header?: never;
      path?: never;
      cookie?: never;
    };
    get?: never;
    put?: never;
    /**
     * Cancel Job
     * @description TASK-104.2: stop an ingestion or a preparation. A step it had not finished is not cached.
     */
    post: operations["cancel_job"];
    delete?: never;
    options?: never;
    head?: never;
    patch?: never;
    trace?: never;
  };
  "/api/models/status": {
    parameters: {
      query?: never;
      header?: never;
      path?: never;
      cookie?: never;
    };
    /**
     * Get Models Status
     * @description Are the planner and writer endpoints online and accepting our credentials? (cached for a few seconds)
     */
    get: operations["get_models_status"];
    put?: never;
    post?: never;
    delete?: never;
    options?: never;
    head?: never;
    patch?: never;
    trace?: never;
  };
  "/api/players": {
    parameters: {
      query?: never;
      header?: never;
      path?: never;
      cookie?: never;
    };
    /** List Players */
    get: operations["list_players"];
    put?: never;
    post?: never;
    delete?: never;
    options?: never;
    head?: never;
    patch?: never;
    trace?: never;
  };
  "/api/players/{slug}": {
    parameters: {
      query?: never;
      header?: never;
      path?: never;
      cookie?: never;
    };
    get?: never;
    /** Put Player */
    put: operations["put_player"];
    post?: never;
    /** Delete Player */
    delete: operations["delete_player"];
    options?: never;
    head?: never;
    patch?: never;
    trace?: never;
  };
  "/api/players/{slug}/portrait": {
    parameters: {
      query?: never;
      header?: never;
      path?: never;
      cookie?: never;
    };
    /** Get Portrait */
    get: operations["get_portrait"];
    /**
     * Put Portrait
     * @description Set the player's portrait: the request body is the image itself (PNG, JPEG or WebP).
     */
    put: operations["put_portrait"];
    post?: never;
    /** Delete Portrait */
    delete: operations["delete_portrait"];
    options?: never;
    head?: never;
    patch?: never;
    trace?: never;
  };
  "/api/prepare": {
    parameters: {
      query?: never;
      header?: never;
      path?: never;
      cookie?: never;
    };
    get?: never;
    put?: never;
    /**
     * Prepare
     * @description TASK-104.1: get a card ready for a game of a saved player and an opening, in the background (follow it on
     *     ``GET /api/jobs/{job_id}``). A step done before is taken from its cache; when both were, the job is done at once.
     *     Then ``POST /api/games`` with the card, the player and the opening, and no run.
     */
    post: operations["prepare"];
    delete?: never;
    options?: never;
    head?: never;
    patch?: never;
    trace?: never;
  };
  "/api/runs": {
    parameters: {
      query?: never;
      header?: never;
      path?: never;
      cookie?: never;
    };
    /** List Runs */
    get: operations["list_runs"];
    put?: never;
    post?: never;
    delete?: never;
    options?: never;
    head?: never;
    patch?: never;
    trace?: never;
  };
  "/api/runs/{run_id}": {
    parameters: {
      query?: never;
      header?: never;
      path?: never;
      cookie?: never;
    };
    /** Get Run */
    get: operations["get_run"];
    put?: never;
    post?: never;
    delete?: never;
    options?: never;
    head?: never;
    patch?: never;
    trace?: never;
  };
  "/api/settings": {
    parameters: {
      query?: never;
      header?: never;
      path?: never;
      cookie?: never;
    };
    /**
     * Get Settings
     * @description Every setting the form covers: its value in the file (null: not set), its default, its hint. API keys are
     *     never sent, only whether one is set. ``problem`` says why the file as it is cannot be used.
     */
    get: operations["get_settings"];
    /**
     * Put Settings
     * @description Write the form into the settings file (its comments and the keys the form does not cover stay). Refused, the
     *     file unchanged, when the settings it would give cannot be used. They apply at once; ``[server]`` at the next
     *     start. A key left null keeps the stored one; an empty one removes it.
     */
    put: operations["put_settings"];
    post?: never;
    delete?: never;
    options?: never;
    head?: never;
    patch?: never;
    trace?: never;
  };
}
export type webhooks = Record<string, never>;
export interface components {
  schemas: {
    /**
     * Accepted
     * @description The work was started in the background; poll the game to follow it.
     */
    Accepted: {
      /**
       * Accepted
       * @default true
       * @constant
       */
      accepted: true;
    };
    /** AcceptedEvent */
    AcceptedEvent: {
      /**
       * Actor Ids
       * @default []
       */
      actor_ids: string[];
      /**
       * Description
       * @default
       */
      description: string;
      /**
       * Public
       * @description true if everyone present could perceive it
       * @default true
       */
      public: boolean;
      /**
       * @description Why only some know it (read when public is false, and for an answer to the player's private_speech): confidential when the actor chose who would know (a lowered voice, a word aside or into one ear, something shown to one person only, asked to be kept between them, hidden from the others, an answer given quietly to someone who whispered); physical when no one chose but the others could not perceive it (out of sight or earshot, something one person noticed, words said aloud to no one)
       * @default physical
       */
      scope: components["schemas"]["EventScope"];
      /**
       * Witness Ids
       * @description ids who perceived it first-hand (include 'player' if the player did)
       */
      witness_ids: string[];
    };
    /**
     * ActionKind
     * @description What produced a turn (``LastAction``, replayed by a swipe).
     * @enum {string}
     */
    ActionKind: "turn" | "chapter" | "close";
    /** ActorDirection */
    ActorDirection: {
      /**
       * Character Id
       * @default
       */
      character_id: string;
      /**
       * Note
       * @description Private nudge for this NPC: what they want or will try now. Never a script of their lines.
       * @default
       */
      note: string;
    };
    /** ActorStep */
    ActorStep: {
      /**
       * Action
       * @description What you physically do (may be empty)
       * @default
       */
      action: string;
      /**
       * Exact Words
       * @description Only if your record limits how you speak (only another language or script, only single words, only signs): everything you say aloud, exactly as it is said - e.g. the Russian itself, in Cyrillic. speech_intent still gives its plain meaning. Else empty
       * @default
       */
      exact_words: string;
      facts: components["schemas"]["FactsShown"] | null;
      /**
       * Inner Thought
       * @description Private thought (never shown to others)
       * @default
       */
      inner_thought: string;
      /**
       * Intent
       * @description What you are trying to achieve right now
       * @default
       */
      intent: string;
      /**
       * Key Phrase
       * @description A short exact phrase that must be said verbatim (a name, a promise, a password), else empty
       * @default
       */
      key_phrase: string;
      /**
       * @description discriminator enum property added by openapi-typescript
       * @enum {string}
       */
      kind: "actor";
      memory: components["schemas"]["MemoryTrace"] | null;
      /**
       * Mood
       * @description One or two words
       * @default
       */
      mood: string;
      /**
       * Perception
       * @description What you noticed this beat
       * @default
       */
      perception: string;
      /**
       * Proposed Events
       * @description World changes you attempt (the Game Master decides outcomes)
       */
      proposed_events: string[];
      /**
       * Reveals
       * @description Private facts/secrets you deliberately disclose in this beat, and to whom
       */
      reveals: components["schemas"]["Reveal"][];
      /**
       * Speech Intent
       * @description What you actually say aloud, as a plain gist - a writer will voice it in your style (empty if silent). Only words you would really say, the way you would say them; what you are after stays in intent and inner_thought
       * @default
       */
      speech_intent: string;
    };
    /** AdjudicatorStep */
    AdjudicatorStep: {
      /**
       * Accepted Events
       * @default []
       */
      accepted_events: components["schemas"]["AcceptedEvent"][];
      beat_sheet: components["schemas"]["BeatSheet"];
      /**
       * @description landed = the director's current beat has played out; blocked = events made it impossible or irrelevant; else in_progress
       * @default in_progress
       */
      beat_status: components["schemas"]["BeatStatus"];
      /**
       * Confidential Reveals
       * @description the facts of the NPC reveals you keep that were told in confidence (said aside or quietly, the NPC choosing who would hear), each copied verbatim from the proposal; a secret said openly before whoever was there, or aloud to no one, is not listed; empty when none
       */
      confidential_reveals: string[];
      /**
       * @description Only in the chapter finale while its climax is open: what the player did with the chapter's question this turn. decided / refused = they answered it, by a finished act or plain words of their own, in whatever form (their own words, another form than the one asked for, an option of their own that disposes of the question), whether or not anyone has reacted to it yet. A plain refusal to do what the question asks ('I will not', 'I close nothing') is an answer (refused), also when it sits inside another act; deferred = they put it off; none = it was not put to them yet, or they are working on it (asking, bargaining, reading, an act begun but not finished, an offer made on a condition, a promise to do here something they have not done yet). After the climax is settled: none
       * @default none
       */
      finale_answer: components["schemas"]["FinaleAnswer"];
      /**
       * Finale Outcome
       * @description Only in the chapter finale, on the turn its climax is reached or abandoned: one line on how the chapter's central question was answered, from what was said and done this turn and by whom — never from the wording of the completion condition. Else empty (also on every turn after it)
       * @default
       */
      finale_outcome: string;
      /**
       * @description discriminator enum property added by openapi-typescript
       * @enum {string}
       */
      kind: "adjudicator";
      /**
       * Milestone Updates
       * @default []
       */
      milestone_updates: components["schemas"]["MilestoneUpdate"][];
      /**
       * New People
       * @description Named people this beat brings in who are neither in the cast nor introduced in play yet (refer to them by name below). Empty if none.
       */
      new_people: components["schemas"]["NewPerson"][];
      /**
       * Npc Updates
       * @default []
       */
      npc_updates: components["schemas"]["NPCUpdate"][];
      /**
       * Objects Added
       * @default []
       */
      objects_added: string[];
      /**
       * Objects Removed
       * @default []
       */
      objects_removed: string[];
      /**
       * Rejected
       * @default []
       */
      rejected: components["schemas"]["Rejection"][];
      /**
       * Rejected Reveals
       * @description the facts of the NPC reveals you reject, each copied verbatim from the proposal; empty when you reject none
       */
      rejected_reveals: string[];
      /**
       * Same As
       * @description Rarely: a place or thing given its own id earlier that is really one listed under another id (the same room under another name). The newer id is merged into the older. Never for two things that are only alike
       */
      same_as: components["schemas"]["SameAs"][];
      /**
       * Scene Closed
       * @description true if this beat ends the scene (location/time jump or scene goal resolved)
       * @default false
       */
      scene_closed: boolean;
      /**
       * Scene Summary
       * @description If scene_closed: 2-4 sentence factual summary of the scene. Keep every arrangement still ahead (who arrives or leaves when, appointments, plans), with its day and time exactly as set (e.g. 'Claire lands Friday at 6:20 a.m.')
       * @default
       */
      scene_summary: string;
      scene_update: components["schemas"]["SceneUpdate"];
      /**
       * Story Moved Recorded
       * @default true
       */
      story_moved_recorded: boolean;
      /**
       * Thread Updates
       * @default []
       */
      thread_updates: components["schemas"]["ThreadUpdate"][];
      /**
       * Times Done
       * @description Ids of TIMES SET entries ('a1') that this beat keeps, calls off or ends. Empty if none
       */
      times_done: string[];
      /**
       * Times Set
       * @description Times this beat sets, or the story so far set, that TIMES SET does not list yet: a meeting, an arrival, the start of an event, a deadline, a countdown. Empty if none
       */
      times_set: components["schemas"]["TimeSet"][];
      /**
       * Turn Summary
       * @description 1-2 factual sentences: what happened this turn (for the story log)
       * @default
       */
      turn_summary: string;
    };
    /**
     * AnalysisEdit
     * @description TASK-117.1: a card's step 1 as edited: its analysis and its characters' records.
     */
    AnalysisEdit: {
      analysis: components["schemas"]["CardAnalysis-Input"];
      /** Characters */
      characters: components["schemas"]["CharacterRecord-Input"][];
    };
    /**
     * AnalysisSaved
     * @description TASK-117.1: a card's step 1 saved as edited.
     */
    AnalysisSaved: {
      analysis: components["schemas"]["CardAnalysisView"];
      /** Prepared Removed */
      prepared_removed: number;
    };
    /**
     * Appointment
     * @description TASK-042.4: a time set in the story (a meeting, the start of an event, a countdown), held on the clock.
     */
    Appointment: {
      /** At */
      at: number;
      /**
       * Done Turn
       * @default -1
       */
      done_turn: number;
      /**
       * Due Turn
       * @default -1
       */
      due_turn: number;
      /** Id */
      id: string;
      /**
       * Set Turn
       * @default 0
       */
      set_turn: number;
      /** What */
      what: string;
      /**
       * Words
       * @default
       */
      words: string;
    };
    /** AppointmentReadout */
    AppointmentReadout: {
      /**
       * Done Turn
       * @default -1
       */
      done_turn: number;
      /** Id */
      id: string;
      /** What */
      what: string;
      /** When */
      when: string;
    };
    /** ArcPlannerStep */
    ArcPlannerStep: {
      arc: components["schemas"]["DirectorArc-Output"];
      /**
       * Carried Over
       * @description Unfinished milestones/threads of the ended chapter that the new arc picks up (title + how)
       */
      carried_over: string[];
      /**
       * Dropped
       * @description Unfinished milestones of the ended chapter that no longer matter (title + why)
       */
      dropped: string[];
      /**
       * Entries
       * @default []
       */
      entries: components["schemas"]["PlannedEntry"][];
      /**
       * @description discriminator enum property added by openapi-typescript
       * @enum {string}
       */
      kind: "arc_planner";
      /**
       * New Threads
       * @description 1-3 new threads seeded by the ending (ids must not reuse existing ones)
       */
      new_threads: components["schemas"]["Thread-Output"][];
      /**
       * Previous Summary
       * @description 3-5 sentence summary of the chapter that just ended
       * @default
       */
      previous_summary: string;
      scene: components["schemas"]["ChapterScene"];
      /**
       * Time Skip
       * @description How much time passes before the new chapter (may be 'none')
       * @default
       */
      time_skip: string;
      /**
       * Title
       * @description Title of the new chapter
       * @default
       */
      title: string;
    };
    /** ArcRevision */
    ArcRevision: {
      /** Reason */
      reason: string;
      /**
       * Replaced Milestones
       * @default []
       */
      replaced_milestones: string[];
      /** Turn */
      turn: number;
    };
    /**
     * ArcState
     * @enum {string}
     */
    ArcState: "active" | "finale" | "awaiting_choice" | "ended";
    /**
     * AskItem
     * @description TASK-022: something an NPC asked for, demanded or offered, and what came of it (``stages.asks``).
     */
    AskItem: {
      /** First Turn */
      first_turn: number;
      /**
       * Outcome
       * @default
       */
      outcome: string;
      /** @default open */
      status: components["schemas"]["AskStatus"];
      /**
       * Times Since
       * @default 0
       */
      times_since: number;
      /** What */
      what: string;
    };
    /**
     * AskStatus
     * @description What came of something an NPC asked for, demanded or offered (``state.AskItem``).
     * @enum {string}
     */
    AskStatus: "answered" | "refused" | "done" | "dropped" | "open";
    /**
     * AsksStep
     * @description TASK-022: the list of what each NPC has asked for, and what came of it, brought up to date from the lists as
     *     built at ``since`` and the turn log after it (TASK-064), or not (``error``: the list built before stays).
     */
    AsksStep: {
      /**
       * Asks
       * @default {}
       */
      asks: {
        [key: string]: components["schemas"]["AskItem"][];
      };
      /**
       * Dropped Ids
       * @default []
       */
      dropped_ids: string[];
      /**
       * Error
       * @default
       */
      error: string;
      /**
       * @description discriminator enum property added by openapi-typescript
       * @enum {string}
       */
      kind: "asks";
      /**
       * Since
       * @default -1
       */
      since: number;
      /**
       * Upto
       * @default 0
       */
      upto: number;
    };
    /**
     * BaseView
     * @description The parts of the ingested session the game view shows.
     */
    BaseView: {
      analysis: components["schemas"]["CardAnalysis-Output"] | null;
      /** Card Id */
      card_id: string;
      /** Card Name */
      card_name: string;
      /**
       * Characters
       * @default []
       */
      characters: components["schemas"]["CharacterRecord-Output"][];
      player_integration: components["schemas"]["PlayerIntegration-Output"] | null;
      /**
       * Threads
       * @default []
       */
      threads: components["schemas"]["Thread-Output"][];
    };
    /** BeatCandidate */
    BeatCandidate: {
      /**
       * Description
       * @description What should happen in the world next (not prose, not player actions)
       * @default
       */
      description: string;
      /**
       * @description Only in the chapter finale while its climax is open: what this beat changes. question = it puts the chapter's question to the player (when staging the finale, or re-framing it in a new scene); consequence = something threatened earlier now happens, or a deadline that was set runs out; opposition = someone with a stake acts on their own without waiting for the player; stakes = the price of one of the answers rises (what it costs, who pays for it, how soon) — never a new discovery, place or thing to examine; none = nothing new (a demand restated, waiting). Outside the finale: none
       * @default none
       */
      finale_move: components["schemas"]["FinaleMove"];
      /** @default advance */
      kind: components["schemas"]["BeatKind"];
      /**
       * Milestone Id
       * @description id of the open milestone this beat moves toward, else empty (a beat on the player's own business)
       * @default
       */
      milestone_id: string;
      /**
       * @description high = forces the player to choose or act right now (a dilemma, a threat, an ultimatum); medium = something shifts and invites a response; low = texture, character, relationship, room to breathe or explore
       * @default medium
       */
      pressure: components["schemas"]["Pressure"];
      /**
       * Rationale
       * @default
       */
      rationale: string;
      scores: components["schemas"]["BeatScores"];
      /**
       * Skips Time
       * @description true if the beat jumps ahead in time, or moves the player to another place without the player going there
       * @default false
       */
      skips_time: boolean;
      /**
       * Surprise Id
       * @description planned surprise id if this realises one, else empty
       * @default
       */
      surprise_id: string;
      /**
       * Thread Id
       * @description thread it acts on
       * @default
       */
      thread_id: string;
    };
    /**
     * BeatKind
     * @enum {string}
     */
    BeatKind: "advance" | "complicate" | "surprise" | "breather";
    /** BeatScores */
    BeatScores: {
      /**
       * Npc Motive
       * @description 0-3: driven by an NPC's own goals
       * @default 0
       */
      npc_motive: number;
      /**
       * Payoff
       * @description 0-3: pays off or advances an established thread
       * @default 0
       */
      payoff: number;
      /**
       * Plausibility
       * @description 0-3: follows from established facts
       * @default 0
       */
      plausibility: number;
      /**
       * Player Fit
       * @description 0-3: builds on what the player is doing and cares about right now
       * @default 0
       */
      player_fit: number;
      /**
       * Reversibility
       * @description 0-3: leaves room to recover / change course
       * @default 0
       */
      reversibility: number;
    };
    /** BeatSheet */
    BeatSheet: {
      /**
       * Closing Hook
       * @description Optional, usually empty: empty when the last moment already hands the turn to the player, since a hook would say it again. Otherwise something new after the last moment, in under 20 words, handing the turn to the player: what a character says or does toward them, or a change they can act on (e.g. 'She slides the shard back across the table to you.'); never a moment's line said again, never a still picture of the room or an object at rest. Match the beat's pressure: at low or medium pressure no question to answer now, no order, no demand; only a high-pressure beat ends on something that demands a response. No narrator's question to the player, no recap.
       * @default
       */
      closing_hook: string;
      /**
       * @description short = 1 paragraph, medium = 2-3, long = 4-5
       * @default medium
       */
      length: components["schemas"]["ProseLength"];
      /**
       * May State
       * @description Facts the prose may now reveal (things you perceive or learn), written to the player as 'you' (never their name); the writer shows them through what is seen, said and done
       */
      may_state: string[];
      /**
       * Moments
       * @description What happens in this beat, in order
       */
      moments: components["schemas"]["Moment"][];
      /**
       * Outcome
       * @description How your attempts turn out, as observable facts, written to the player as 'you' (never their name). Never the player's feelings, words or new actions.
       * @default
       */
      outcome: string;
    };
    /**
     * BeatStatus
     * @enum {string}
     */
    BeatStatus: "in_progress" | "landed" | "blocked";
    /**
     * Book
     * @description A chat game's book.
     */
    Book: {
      core: components["schemas"]["Core"] | null;
      /**
       * Entries
       * @default []
       */
      entries: components["schemas"]["BookEntry"][];
      /**
       * Kept To
       * @default -1
       */
      kept_to: number;
      /**
       * Next Id
       * @default 1
       */
      next_id: number;
      /**
       * Present
       * @default []
       */
      present: number[];
    };
    /**
     * BookEdit
     * @description TASK-048.7: the player's change to an entry of a chat game's book; only the fields given change. A change
     *     to the name or the text locks the entry against the keeper unless ``locked`` is given too.
     */
    BookEdit: {
      /** About */
      about?: string | null;
      /** Aliases */
      aliases?: string[] | null;
      /** Deleted */
      deleted?: boolean | null;
      /** Kind */
      kind?: string | null;
      /** Lately */
      lately?: string | null;
      /** Locked */
      locked?: boolean | null;
      /** Name */
      name?: string | null;
      /** Pinned */
      pinned?: boolean | null;
      /** Status */
      status?: string | null;
      /** Where */
      where?: string | null;
    };
    /**
     * BookEntry
     * @description One entry of the book.
     */
    BookEntry: {
      /**
       * About
       * @default
       */
      about: string;
      /**
       * Aliases
       * @default []
       */
      aliases: string[];
      /**
       * Card
       * @default false
       */
      card: boolean;
      /**
       * Deleted
       * @default false
       */
      deleted: boolean;
      /**
       * First Turn
       * @default 0
       */
      first_turn: number;
      /** Id */
      id: number;
      /**
       * Kind
       * @default person
       */
      kind: string;
      /**
       * Lately
       * @default
       */
      lately: string;
      /**
       * Locked
       * @default false
       */
      locked: boolean;
      /** Name */
      name: string;
      /**
       * Pinned
       * @default false
       */
      pinned: boolean;
      /**
       * Rev
       * @default 0
       */
      rev: number;
      /**
       * Seen
       * @default []
       */
      seen: number[];
      /**
       * Status
       * @default in play
       */
      status: string;
      /**
       * Where
       * @default
       */
      where: string;
      /**
       * Written
       * @default 0
       */
      written: number;
    };
    /**
     * BookStep
     * @description TASK-048.7: the player changed an entry of the book (its text, which locks it, or a flag).
     */
    BookStep: {
      /**
       * Changes
       * @default {}
       */
      changes: {
        [key: string]: unknown;
      };
      /**
       * Entry Id
       * @default -1
       */
      entry_id: number;
      /**
       * @description discriminator enum property added by openapi-typescript
       * @enum {string}
       */
      kind: "book";
      /**
       * Name
       * @default
       */
      name: string;
    };
    /**
     * Briefing
     * @description One section of the planners' prompts, as the director and the adjudicator are given it now.
     */
    Briefing: {
      /**
       * Key
       * @enum {string}
       */
      key: "clock" | "place" | "layout" | "gauges" | "calendar";
      /** Text */
      text: string;
    };
    /** CalendarDay */
    "CalendarDay-Input": {
      /**
       * Events
       * @description The day's events, in the card's order, each word for word
       */
      events?: components["schemas"]["CalendarEvent-Input"][];
      /**
       * Name
       * @description The day's name as the card gives it ('Monday', 'Day 1')
       * @default
       */
      name: string;
    };
    /** CalendarDay */
    "CalendarDay-Output": {
      /**
       * Events
       * @description The day's events, in the card's order, each word for word
       */
      events: components["schemas"]["CalendarEvent-Output"][];
      /**
       * Name
       * @description The day's name as the card gives it ('Monday', 'Day 1')
       * @default
       */
      name: string;
    };
    /** CalendarEvent */
    "CalendarEvent-Input": {
      /**
       * Part
       * @description The part of the day the card puts it in, in the card's own word ('night'); else empty
       * @default
       */
      part: string;
      /**
       * Text
       * @description The event, copied word for word from the card (one sentence or a few that belong together)
       * @default
       */
      text: string;
    };
    /** CalendarEvent */
    "CalendarEvent-Output": {
      /**
       * Part
       * @description The part of the day the card puts it in, in the card's own word ('night'); else empty
       * @default
       */
      part: string;
      /**
       * Text
       * @description The event, copied word for word from the card (one sentence or a few that belong together)
       * @default
       */
      text: string;
    };
    /** CalendarEventReadout */
    CalendarEventReadout: {
      /** Day */
      day: number;
      /** Id */
      id: string;
      /**
       * Part
       * @default
       */
      part: string;
      /**
       * Played Turn
       * @default -1
       */
      played_turn: number;
      /**
       * State
       * @enum {string}
       */
      state: "played" | "due" | "later";
      /** Text */
      text: string;
    };
    /** CalendarReadout */
    CalendarReadout: {
      /**
       * Events
       * @default []
       */
      events: components["schemas"]["CalendarEventReadout"][];
      /** Today */
      today: number;
      /** Today Label */
      today_label: string;
    };
    /**
     * CameOut
     * @description TASK-121.3: a thing that came out or was done in a chapter (a truth told, a secret out, a person met, a thing
     *     found, built, read out, paid or ruled), as the close's own call wrote it. Kept as written, like ``KeptChoice``: no
     *     later call rewrites it (only ``prompts.capped_came_out`` leaves it out). The arc planner reads them so that no
     *     milestone asks for one again (TASK-121: 20 of 42 later closes planned something already out or done).
     */
    CameOut: {
      /** Chapter */
      chapter: number;
      /** Text */
      text: string;
    };
    /**
     * CandidateRecord
     * @description A candidate beat as the director recorded it (``BeatCandidate``, as it was when recorded).
     */
    CandidateRecord: {
      /**
       * Description
       * @default
       */
      description: string;
      /** @default none */
      finale_move: components["schemas"]["FinaleMove"];
      /** @default advance */
      kind: components["schemas"]["BeatKind"];
      /**
       * Milestone Id
       * @default
       */
      milestone_id: string;
      pressure: components["schemas"]["Pressure"] | null;
      /**
       * Rationale
       * @default
       */
      rationale: string;
      /**
       * Scores
       * @default {}
       */
      scores: {
        [key: string]: number;
      };
      /**
       * Skips Time
       * @default false
       */
      skips_time: boolean;
      /**
       * Surprise Id
       * @default
       */
      surprise_id: string;
      /**
       * Thread Id
       * @default
       */
      thread_id: string;
    };
    /** CardAnalysis */
    "CardAnalysis-Input": {
      /**
       * Canon Facts
       * @description Concrete, story-relevant facts the card establishes (places, events, factions, items)
       */
      canon_facts?: string[];
      /**
       * @description single_character = one persona; multi_character = several playable personas in one card; scenario_narrator = the card is a world/narrator, not a person
       * @default single_character
       */
      card_kind: components["schemas"]["CardKind"];
      /**
       * Cast
       * @description Every named character the card defines or mentions (do NOT include {{user}})
       */
      cast?: components["schemas"]["CastEntry-Input"][];
      /**
       * Content Notes
       * @description Mature themes or sensitive content present in the card that the director should handle deliberately
       */
      content_notes?: string[];
      /**
       * Factions
       * @description Every group, house, guild, crew or organisation the card names, word for word
       */
      factions?: components["schemas"]["NamedEntity-Input"][];
      /**
       * Implied Player Role
       * @description What role, if any, the card assumes for {{user}} (e.g. 'stranger whose shard was stolen', 'foster sibling'). Empty if none.
       * @default
       */
      implied_player_role: string;
      /**
       * Opening Situation
       * @description The situation established by the card's first message / scenario, in neutral summary form
       * @default
       */
      opening_situation: string;
      /**
       * Places
       * @description Every place the card names (a city, a building, a room, a ship), word for word; not invented ones
       */
      places?: components["schemas"]["NamedEntity-Input"][];
      setting?: components["schemas"]["Setting-Input"];
      /**
       * Style Directives
       * @description Out-of-character / author instructions found in the card (writing style, 'do not break character', formatting rules). Keep them out of the fiction.
       */
      style_directives?: string[];
      /**
       * Things
       * @description Every particular object the card names or singles out (a ring, a ledger, a ship's key), word for word
       */
      things?: components["schemas"]["NamedEntity-Input"][];
    };
    /** CardAnalysis */
    "CardAnalysis-Output": {
      /**
       * Canon Facts
       * @description Concrete, story-relevant facts the card establishes (places, events, factions, items)
       */
      canon_facts: string[];
      /**
       * @description single_character = one persona; multi_character = several playable personas in one card; scenario_narrator = the card is a world/narrator, not a person
       * @default single_character
       */
      card_kind: components["schemas"]["CardKind"];
      /**
       * Cast
       * @description Every named character the card defines or mentions (do NOT include {{user}})
       */
      cast: components["schemas"]["CastEntry-Output"][];
      /**
       * Content Notes
       * @description Mature themes or sensitive content present in the card that the director should handle deliberately
       */
      content_notes: string[];
      /**
       * Factions
       * @description Every group, house, guild, crew or organisation the card names, word for word
       */
      factions: components["schemas"]["NamedEntity-Output"][];
      /**
       * Implied Player Role
       * @description What role, if any, the card assumes for {{user}} (e.g. 'stranger whose shard was stolen', 'foster sibling'). Empty if none.
       * @default
       */
      implied_player_role: string;
      /**
       * Opening Situation
       * @description The situation established by the card's first message / scenario, in neutral summary form
       * @default
       */
      opening_situation: string;
      /**
       * Places
       * @description Every place the card names (a city, a building, a room, a ship), word for word; not invented ones
       */
      places: components["schemas"]["NamedEntity-Output"][];
      setting: components["schemas"]["Setting-Output"];
      /**
       * Style Directives
       * @description Out-of-character / author instructions found in the card (writing style, 'do not break character', formatting rules). Keep them out of the fiction.
       */
      style_directives: string[];
      /**
       * Things
       * @description Every particular object the card names or singles out (a ring, a ledger, a ship's key), word for word
       */
      things: components["schemas"]["NamedEntity-Output"][];
    };
    /**
     * CardAnalysisView
     * @description TASK-104.1: ingestion's step 1 of a card (it reads the card alone), as cached.
     */
    CardAnalysisView: {
      analysis: components["schemas"]["CardAnalysis-Output"];
      /** Characters */
      characters: components["schemas"]["CharacterRecord-Output"][];
      edited: components["schemas"]["StepEdits"] | null;
      /** Trace */
      trace: components["schemas"]["LLMCall"][];
      /**
       * Warnings
       * @default []
       */
      warnings: string[];
    };
    /**
     * CardCalendar
     * @description TASK-034: the days a card's story is played over, each with its own events, as the card states them.
     */
    "CardCalendar-Input": {
      /**
       * Days
       * @description The card's days in order, only when the card itself sets out its story day by day, with each day's own events to be played on that day; empty when it does not (a backstory dated by days, a single date, a deadline or a daily routine is no calendar)
       */
      days?: components["schemas"]["CalendarDay-Input"][];
      /**
       * Parts
       * @description The parts of a day the card names for its calendar ('morning', 'afternoon', 'night'); else empty
       */
      parts?: string[];
      /**
       * Rules
       * @description The card's own rules about its calendar, word for word ('Never skip a day'); else empty
       */
      rules?: string[];
    };
    /**
     * CardCalendar
     * @description TASK-034: the days a card's story is played over, each with its own events, as the card states them.
     */
    "CardCalendar-Output": {
      /**
       * Days
       * @description The card's days in order, only when the card itself sets out its story day by day, with each day's own events to be played on that day; empty when it does not (a backstory dated by days, a single date, a deadline or a daily routine is no calendar)
       */
      days: components["schemas"]["CalendarDay-Output"][];
      /**
       * Parts
       * @description The parts of a day the card names for its calendar ('morning', 'afternoon', 'night'); else empty
       */
      parts: string[];
      /**
       * Rules
       * @description The card's own rules about its calendar, word for word ('Never skip a day'); else empty
       */
      rules: string[];
    };
    /** CardDeleted */
    CardDeleted: {
      /** Deleted */
      deleted: string;
    };
    /** CardDetail */
    CardDetail: {
      /** Alternate Greetings */
      alternate_greetings: string[];
      /** Calendar */
      calendar: {
        [key: string]: unknown;
      } | null;
      /** Card Id */
      card_id: string;
      /** Char Counts */
      char_counts: {
        [key: string]: number;
      };
      /** Character Book */
      character_book: components["schemas"]["LoreEntry"][];
      /**
       * Creator
       * @default
       */
      creator: string;
      /**
       * Creator Notes
       * @default
       */
      creator_notes: string;
      /**
       * Depth Prompt
       * @default
       */
      depth_prompt: string;
      /**
       * Depth Prompt Depth
       * @default 4
       */
      depth_prompt_depth: number;
      /**
       * Depth Prompt Role
       * @default system
       */
      depth_prompt_role: string;
      /**
       * Description
       * @default
       */
      description: string;
      /**
       * First Mes
       * @default
       */
      first_mes: string;
      /** Gauges */
      gauges: {
        [key: string]: unknown;
      } | null;
      /**
       * Mes Example
       * @default
       */
      mes_example: string;
      /** Name */
      name: string;
      /**
       * Personality
       * @default
       */
      personality: string;
      /**
       * Post History Instructions
       * @default
       */
      post_history_instructions: string;
      /**
       * Scenario
       * @default
       */
      scenario: string;
      /** Source File */
      source_file: string;
      /** Spec */
      spec: string;
      /**
       * System Prompt
       * @default
       */
      system_prompt: string;
      /** Tags */
      tags: string[];
    };
    /**
     * CardGauge
     * @description TASK-036: one number the card keeps in its status line, as the card states it.
     */
    "CardGauge-Input": {
      /**
       * Driver
       * @description The card's own sentence that says what moves it, copied word for word ('Oxygen falls when MARGUERITE is displeased.'); empty when the card states none
       * @default
       */
      driver: string;
      /**
       * Driver Direction
       * @description With a driver: 'down' if the driver makes it fall, 'up' if it makes it rise; else empty
       * @default
       */
      driver_direction: string;
      /**
       * Label
       * @description The value's label exactly as the card's status line writes it ('O₂', 'Hull')
       * @default
       */
      label: string;
      /**
       * Maximum
       * @description The highest value it can have (100 for a percentage)
       * @default 100
       */
      maximum: number;
      /**
       * Measures
       * @description One line on what the number measures in the story, in the card's terms ('the breathable air aboard the Orison, which MARGUERITE controls'): one thing, never the player's mood
       * @default
       */
      measures: string;
      /**
       * Minimum
       * @description The lowest value it can have (0 for a percentage)
       * @default 0
       */
      minimum: number;
      /**
       * Perceived By
       * @description Who in the story can read the number, by name as the card writes them, when the card limits it; empty: everyone present can (a readout, a gauge on the wall)
       */
      perceived_by?: string[];
      /**
       * Start
       * @description Its value in the card's first message's own status line
       * @default 0
       */
      start: number;
      /**
       * Thresholds
       * @description Only with a driver: 2 or 3 values where it starts to matter in the story, the last at its floor (the minimum for a gauge that falls), each with what it changes while it holds. The floor's line is what the floor means in the story, and it must be playable: the party cannot stay, someone collapses; never the end of the game. Empty without a driver
       */
      thresholds?: components["schemas"]["GaugeThreshold-Input"][];
      /**
       * Unit
       * @description Its unit as the card writes it ('%'); else empty
       * @default
       */
      unit: string;
    };
    /**
     * CardGauge
     * @description TASK-036: one number the card keeps in its status line, as the card states it.
     */
    "CardGauge-Output": {
      /**
       * Driver
       * @description The card's own sentence that says what moves it, copied word for word ('Oxygen falls when MARGUERITE is displeased.'); empty when the card states none
       * @default
       */
      driver: string;
      /**
       * Driver Direction
       * @description With a driver: 'down' if the driver makes it fall, 'up' if it makes it rise; else empty
       * @default
       */
      driver_direction: string;
      /**
       * Label
       * @description The value's label exactly as the card's status line writes it ('O₂', 'Hull')
       * @default
       */
      label: string;
      /**
       * Maximum
       * @description The highest value it can have (100 for a percentage)
       * @default 100
       */
      maximum: number;
      /**
       * Measures
       * @description One line on what the number measures in the story, in the card's terms ('the breathable air aboard the Orison, which MARGUERITE controls'): one thing, never the player's mood
       * @default
       */
      measures: string;
      /**
       * Minimum
       * @description The lowest value it can have (0 for a percentage)
       * @default 0
       */
      minimum: number;
      /**
       * Perceived By
       * @description Who in the story can read the number, by name as the card writes them, when the card limits it; empty: everyone present can (a readout, a gauge on the wall)
       */
      perceived_by: string[];
      /**
       * Start
       * @description Its value in the card's first message's own status line
       * @default 0
       */
      start: number;
      /**
       * Thresholds
       * @description Only with a driver: 2 or 3 values where it starts to matter in the story, the last at its floor (the minimum for a gauge that falls), each with what it changes while it holds. The floor's line is what the floor means in the story, and it must be playable: the party cannot stay, someone collapses; never the end of the game. Empty without a driver
       */
      thresholds: components["schemas"]["GaugeThreshold-Output"][];
      /**
       * Unit
       * @description Its unit as the card writes it ('%'); else empty
       * @default
       */
      unit: string;
    };
    /**
     * CardGauges
     * @description TASK-036: the numbers a card keeps in a status line it asks for, with the line's format.
     */
    "CardGauges-Input": {
      /**
       * Card Sentences
       * @description Every sentence of the card about the status line or its values (how to write it, when to update it, what moves the values), copied word for word; else empty
       */
      card_sentences?: string[];
      /**
       * Format
       * @description The status line's format, copied word for word from the card ('[O₂: 00% | Hull: 00% | Location: deck, area]'); empty when the card asks for no status line with numbers
       * @default
       */
      format: string;
      /**
       * Gauges
       * @description Every number in that status line, in its order; empty when the card states none. Not a place, a time or a name: those are not gauges
       */
      gauges?: components["schemas"]["CardGauge-Input"][];
    };
    /**
     * CardGauges
     * @description TASK-036: the numbers a card keeps in a status line it asks for, with the line's format.
     */
    "CardGauges-Output": {
      /**
       * Card Sentences
       * @description Every sentence of the card about the status line or its values (how to write it, when to update it, what moves the values), copied word for word; else empty
       */
      card_sentences: string[];
      /**
       * Format
       * @description The status line's format, copied word for word from the card ('[O₂: 00% | Hull: 00% | Location: deck, area]'); empty when the card asks for no status line with numbers
       * @default
       */
      format: string;
      /**
       * Gauges
       * @description Every number in that status line, in its order; empty when the card states none. Not a place, a time or a name: those are not gauges
       */
      gauges: components["schemas"]["CardGauge-Output"][];
    };
    /**
     * CardKind
     * @enum {string}
     */
    CardKind: "single_character" | "multi_character" | "scenario_narrator";
    /**
     * CardLayout
     * @description TASK-037.4: the places a card lays out, with what each is part of and the ways between them, as it states
     *     them; and TASK-037.8's rulings, settled once where it leaves open how they sit.
     */
    "CardLayout-Input": {
      /**
       * Opening In
       * @description The listed place the card's opening scene is in or part of, by its name; else empty
       * @default
       */
      opening_in: string;
      /**
       * Places
       * @description Only when the card lays out places (the decks of a ship and what is on each, the rooms of a house, a town's streets and addresses): every such place, in the card's order. Empty when it names places without laying them out
       */
      places?: components["schemas"]["LayoutPlace-Input"][];
      /**
       * Rulings
       * @description Only with listed places: where the card leaves open how they sit to each other and play will need it (which deck is the top), the most plausible reading of the card, settled once; at most 4. Empty when nothing needs settling
       */
      rulings?: components["schemas"]["LayoutRuling-Input"][];
    };
    /**
     * CardLayout
     * @description TASK-037.4: the places a card lays out, with what each is part of and the ways between them, as it states
     *     them; and TASK-037.8's rulings, settled once where it leaves open how they sit.
     */
    "CardLayout-Output": {
      /**
       * Opening In
       * @description The listed place the card's opening scene is in or part of, by its name; else empty
       * @default
       */
      opening_in: string;
      /**
       * Places
       * @description Only when the card lays out places (the decks of a ship and what is on each, the rooms of a house, a town's streets and addresses): every such place, in the card's order. Empty when it names places without laying them out
       */
      places: components["schemas"]["LayoutPlace-Output"][];
      /**
       * Rulings
       * @description Only with listed places: where the card leaves open how they sit to each other and play will need it (which deck is the top), the most plausible reading of the card, settled once; at most 4. Empty when nothing needs settling
       */
      rulings: components["schemas"]["LayoutRuling-Output"][];
    };
    /** CardList */
    CardList: {
      /** Cards */
      cards: components["schemas"]["CardSummary"][];
      /** Errors */
      errors: {
        [key: string]: string;
      };
    };
    /**
     * CardSaved
     * @description TASK-104.3: a card written; its id changes with its content.
     */
    CardSaved: {
      card: components["schemas"]["CardSummary"];
      /** Card Id */
      card_id: string;
    };
    /** CardSummary */
    CardSummary: {
      /** Avatar */
      avatar: boolean;
      /** Card Id */
      card_id: string;
      /** Greetings */
      greetings: number;
      /** Name */
      name: string;
      /** Source File */
      source_file: string;
      /** Spec */
      spec: string;
      /** Tags */
      tags: string[];
      /** Total Chars */
      total_chars: number;
    };
    /**
     * CarriedItem
     * @description Something the player carries; NPCs only see the items that are not concealed.
     */
    CarriedItem: {
      /**
       * Assumed
       * @description Openings only: true if the player never said they carry it (the card or the scene merely implies it); only the player can confirm or deny an assumed item
       * @default false
       */
      assumed: boolean;
      /**
       * Concealed
       * @description true if it is hidden on the player (tucked in a boot, under a coat) so others cannot see it
       * @default false
       */
      concealed: boolean;
      /**
       * Id
       * @description Empty for something newly carried; to change an item already carried, its id from the inventory (e.g. 'i2')
       * @default
       */
      id: string;
      /**
       * Name
       * @description What the item is, with lasting properties (e.g. 'a folded chart, water-stained'); never where or how it is held right now
       * @default
       */
      name: string;
      /**
       * State
       * @description How it is right now, only while that matters (e.g. 'in hand', 'held to his ear'); empty = put away. Cleared when the location or time changes
       * @default
       */
      state: string;
    };
    /** CastEntry */
    "CastEntry-Input": {
      /**
       * Name
       * @description Character name as used in the card
       * @default
       */
      name: string;
      /**
       * @description primary = a character this card is meant to portray; secondary = NPC with real characterization in the card (own personality/description) or who is present in the opening scene; mentioned = name-only / listed as an associate
       * @default mentioned
       */
      role: components["schemas"]["CastRole"];
      /**
       * Summary
       * @description One-sentence summary
       * @default
       */
      summary: string;
    };
    /** CastEntry */
    "CastEntry-Output": {
      /**
       * Name
       * @description Character name as used in the card
       * @default
       */
      name: string;
      /**
       * @description primary = a character this card is meant to portray; secondary = NPC with real characterization in the card (own personality/description) or who is present in the opening scene; mentioned = name-only / listed as an associate
       * @default mentioned
       */
      role: components["schemas"]["CastRole"];
      /**
       * Summary
       * @description One-sentence summary
       * @default
       */
      summary: string;
    };
    /**
     * CastRole
     * @enum {string}
     */
    CastRole: "primary" | "secondary" | "mentioned";
    /** Chapter */
    Chapter: {
      arc: components["schemas"]["DirectorArc-Output"];
      /**
       * Ending
       * @default
       */
      ending: string;
      /**
       * Milestone Status
       * @default {}
       */
      milestone_status: {
        [key: string]: components["schemas"]["MilestoneStatus"];
      };
      /** Number */
      number: number;
      /**
       * Open Terms
       * @default []
       */
      open_terms: string[];
      /**
       * Summary
       * @default
       */
      summary: string;
      /**
       * Title
       * @default
       */
      title: string;
    };
    /**
     * ChapterChoice
     * @enum {string}
     */
    ChapterChoice: "end" | "continue";
    /** ChapterRequest */
    ChapterRequest: {
      choice: components["schemas"]["ChapterChoice"];
    };
    /**
     * ChapterScene
     * @description TASK-043.1: a new chapter's opening scene names its place as ``SceneUpdate`` does: by a listed id when it is
     *     one, the chapter going on where the last one ended included; a new place by a short name.
     */
    ChapterScene: {
      /**
       * Active Thread Ids
       * @description thread ids live in this scene
       */
      active_thread_ids: string[];
      /**
       * Atmosphere
       * @default
       */
      atmosphere: string;
      /**
       * Location
       * @description The place's short name, a few words that name it and nothing else (for a listed place, its name as listed). Never a description: how it looks goes in atmosphere
       * @default
       */
      location: string;
      /**
       * Notable Objects
       * @description The things in the place, each with its state. Keep the id in front of a thing the scene lists ('[i4] the planner, closed'); a new thing has none
       */
      notable_objects: string[];
      /**
       * Place Id
       * @description The id of the place the chapter opens in, if PLACES lists it (also when the chapter goes on in the place the last one ended in). Empty only for a place that is not listed
       * @default
       */
      place_id: string;
      /**
       * Present Character Ids
       * @description character ids present at the opening (may include 'player')
       */
      present_character_ids: string[];
      /**
       * Scene Goal
       * @description What the opening scene is trying to establish dramatically (not what the player does)
       * @default
       */
      scene_goal: string;
      /**
       * Time
       * @default
       */
      time: string;
    };
    /** CharacterRecord */
    "CharacterRecord-Input": {
      /**
       * Appearance
       * @default
       */
      appearance: string;
      /**
       * Backstory
       * @description Concise backstory (what shaped them)
       * @default
       */
      backstory: string;
      /** Beliefs About Player */
      beliefs_about_player?: components["schemas"]["Knowledge-Input"][];
      /**
       * Boundaries
       * @description Things this character would never do / behavioural constraints for faithful portrayal
       */
      boundaries?: string[];
      /**
       * Fears
       * @description Fears, wounds, vulnerabilities
       */
      fears?: string[];
      goals?: components["schemas"]["Goals-Input"];
      /**
       * History With Player
       * @default
       */
      history_with_player: string;
      /** Id */
      id: string;
      /**
       * Knowledge
       * @description What this character knows about the world/plot. provenance=card if stated, inferred otherwise
       */
      knowledge?: components["schemas"]["Knowledge-Input"][];
      /**
       * Knowledge Limits
       * @description Important things this character does NOT know or is wrong about
       */
      knowledge_limits?: string[];
      /**
       * Name
       * @default
       */
      name: string;
      /**
       * Relationships
       * @description Relationships to other named characters
       */
      relationships?: components["schemas"]["Relationship-Input"][];
      /** @default secondary */
      role: components["schemas"]["CastRole"];
      /**
       * Secrets
       * @description Things they hide from others (including from {{user}})
       */
      secrets?: string[];
      /** Source Card Id */
      source_card_id: string;
      /**
       * Stance Toward Player
       * @default
       */
      stance_toward_player: string;
      /**
       * Summary
       * @description 2-sentence summary of who they are
       * @default
       */
      summary: string;
      /**
       * Traits
       * @description Core personality traits
       */
      traits?: string[];
      voice?: components["schemas"]["Voice-Input"];
    };
    /** CharacterRecord */
    "CharacterRecord-Output": {
      /**
       * Appearance
       * @default
       */
      appearance: string;
      /**
       * Backstory
       * @description Concise backstory (what shaped them)
       * @default
       */
      backstory: string;
      /** Beliefs About Player */
      beliefs_about_player: components["schemas"]["Knowledge-Output"][];
      /**
       * Boundaries
       * @description Things this character would never do / behavioural constraints for faithful portrayal
       */
      boundaries: string[];
      /**
       * Fears
       * @description Fears, wounds, vulnerabilities
       */
      fears: string[];
      goals: components["schemas"]["Goals-Output"];
      /**
       * History With Player
       * @default
       */
      history_with_player: string;
      /** Id */
      id: string;
      /**
       * Knowledge
       * @description What this character knows about the world/plot. provenance=card if stated, inferred otherwise
       */
      knowledge: components["schemas"]["Knowledge-Output"][];
      /**
       * Knowledge Limits
       * @description Important things this character does NOT know or is wrong about
       */
      knowledge_limits: string[];
      /**
       * Name
       * @default
       */
      name: string;
      /**
       * Relationships
       * @description Relationships to other named characters
       */
      relationships: components["schemas"]["Relationship-Output"][];
      /** @default secondary */
      role: components["schemas"]["CastRole"];
      /**
       * Secrets
       * @description Things they hide from others (including from {{user}})
       */
      secrets: string[];
      /** Source Card Id */
      source_card_id: string;
      /**
       * Stance Toward Player
       * @default
       */
      stance_toward_player: string;
      /**
       * Summary
       * @description 2-sentence summary of who they are
       * @default
       */
      summary: string;
      /**
       * Traits
       * @description Core personality traits
       */
      traits: string[];
      voice: components["schemas"]["Voice-Output"];
    };
    /**
     * ChatState
     * @description TASK-047.2: what a chat game plays from: the card's own text and the persona's, kept from its start. The chat is
     *     the transcript's player and prose entries.
     */
    ChatState: {
      book: components["schemas"]["Book"];
      card: components["schemas"]["NormalizedCard"];
      /**
       * Cut
       * @default 0
       */
      cut: number;
      /**
       * Persona
       * @default
       */
      persona: string;
    };
    /**
     * ChatStep
     * @description TASK-047: a chat game's writer call: the preset it was built from and what the request left out.
     */
    ChatStep: {
      /**
       * Book
       * @default []
       */
      book: string[];
      /**
       * Book Tokens
       * @default 0
       */
      book_tokens: number;
      /**
       * Cap
       * @default 0
       */
      cap: number;
      /**
       * Core
       * @default []
       */
      core: string[];
      /**
       * Core Cut
       * @default false
       */
      core_cut: boolean;
      /**
       * Core Tokens
       * @default 0
       */
      core_tokens: number;
      /**
       * Cut
       * @default 0
       */
      cut: number;
      /**
       * Injections
       * @default []
       */
      injections: string[];
      /**
       * @description discriminator enum property added by openapi-typescript
       * @enum {string}
       */
      kind: "chat";
      /**
       * Messages
       * @default 0
       */
      messages: number;
      /**
       * Model
       * @default
       */
      model: string;
      /**
       * Preset
       * @default
       */
      preset: string;
      /**
       * Preset Sha
       * @default
       */
      preset_sha: string;
      /**
       * Tokens
       * @default 0
       */
      tokens: number;
    };
    /**
     * ChronicleStep
     * @description TASK-056: the chronicler's facts of a turn or a closed scene, from the record lane: the events it was given, the
     *     facts kept and those code refused (with why), or the call's ``error`` (no facts for that span).
     */
    ChronicleStep: {
      /**
       * Asked
       * @default []
       */
      asked: string[];
      /**
       * Ended
       * @default []
       */
      ended: components["schemas"]["EndedFact"][];
      /**
       * Error
       * @default
       */
      error: string;
      /**
       * Events
       * @default []
       */
      events: string[];
      /**
       * Facts
       * @default []
       */
      facts: components["schemas"]["FactRecord"][];
      /**
       * @description discriminator enum property added by openapi-typescript
       * @enum {string}
       */
      kind: "chronicle";
      /**
       * Refused
       * @default []
       */
      refused: components["schemas"]["RefusedFact"][];
      /**
       * Repeated
       * @default []
       */
      repeated: string[];
      /**
       * Unconfirmed
       * @default []
       */
      unconfirmed: components["schemas"]["EndedFact"][];
      /**
       * Unit
       * @default
       */
      unit: string;
    };
    /** ClockReadout */
    ClockReadout: {
      /** Day */
      day: number;
      /**
       * Day Name
       * @default
       */
      day_name: string;
      /** Label */
      label: string;
      /** Minute */
      minute: number;
      /** Night Ending */
      night_ending: boolean;
      /** Scene Minutes */
      scene_minutes: number;
      /** Time */
      time: string;
    };
    /**
     * ClockStep
     * @description TASK-042.1: one advance of the scene's clock, by the turn and what caused it.
     */
    ClockStep: {
      /**
       * By
       * @default
       */
      by: string;
      /**
       * Held
       * @default 0
       */
      held: number;
      /** Minutes */
      minutes: number;
      /**
       * Night
       * @default false
       */
      night: boolean;
      /**
       * Step
       * @default
       */
      step: string;
      /** Turn */
      turn: number;
    };
    /**
     * CommandAccepted
     * @description TASK-116.1: the command was started in the background.
     */
    CommandAccepted: {
      /**
       * Accepted
       * @default true
       * @constant
       */
      accepted: true;
      /** Name */
      name: string;
    };
    /**
     * CommandInfo
     * @description TASK-116.1: a slash command the player can give in a staged game.
     */
    CommandInfo: {
      /** Arg */
      arg: string;
      /** Help */
      help: string;
      /** Name */
      name: string;
    };
    /**
     * CommandRequest
     * @description TASK-116.1: a slash command as the player typed it ('/close-chapter', '/add-character <description>').
     */
    CommandRequest: {
      /** Text */
      text: string;
    };
    /**
     * CommitStep
     * @description What a turn changed, as readable lines.
     */
    CommitStep: {
      /**
       * Arc
       * @default
       */
      arc: string;
      /**
       * Beat
       * @default
       */
      beat: string;
      /**
       * Calendar
       * @default []
       */
      calendar: string[];
      /**
       * Clock
       * @default []
       */
      clock: string[];
      /**
       * Events
       * @default []
       */
      events: string[];
      /**
       * Gauges
       * @default []
       */
      gauges: string[];
      /**
       * Introduced
       * @default []
       */
      introduced: string[];
      /**
       * @description discriminator enum property added by openapi-typescript
       * @enum {string}
       */
      kind: "commit";
      /**
       * Milestones
       * @default []
       */
      milestones: string[];
      /**
       * Nlp Names
       * @default {}
       */
      nlp_names: {
        [key: string]: unknown;
      };
      /**
       * Places
       * @default []
       */
      places: string[];
      /**
       * Planned Exits
       * @default []
       */
      planned_exits: string[];
      /**
       * Reveals
       * @default []
       */
      reveals: string[];
      /**
       * Scene
       * @default []
       */
      scene: string[];
      /**
       * Scene Closed
       * @default
       */
      scene_closed: string;
      /**
       * Threads
       * @default []
       */
      threads: string[];
      /**
       * Unknown Ids
       * @default []
       */
      unknown_ids: string[];
    };
    /**
     * ConsolidateStep
     * @description TASK-055: one character's memories of a closed scene, from the record lane: the events it was given, the
     *     memories kept and those the checks dropped (with why), or the call's ``error`` (it keeps its raw events).
     */
    ConsolidateStep: {
      /**
       * Character Id
       * @default
       */
      character_id: string;
      /**
       * Cut
       * @default {}
       */
      cut: {
        [key: string]: string;
      };
      /**
       * Dropped
       * @default []
       */
      dropped: components["schemas"]["DroppedMemory"][];
      /**
       * Error
       * @default
       */
      error: string;
      /**
       * Events
       * @default []
       */
      events: string[];
      /**
       * @description discriminator enum property added by openapi-typescript
       * @enum {string}
       */
      kind: "consolidate";
      /**
       * Memories
       * @default []
       */
      memories: components["schemas"]["MemoryRecord"][];
      /**
       * Scene
       * @default 0
       */
      scene: number;
    };
    /** ContinuityIssue */
    ContinuityIssue: {
      /**
       * Fix
       * @description A concrete instruction for the writer to fix it
       * @default
       */
      fix: string;
      /** @default other */
      kind: components["schemas"]["IssueKind"];
      /**
       * Problem
       * @description What is wrong, in one sentence
       * @default
       */
      problem: string;
      /**
       * Quote
       * @description A short exact quote from the prose where the problem is
       * @default
       */
      quote: string;
    };
    /** ContinuityStep */
    ContinuityStep: {
      /**
       * Checks
       * @default []
       */
      checks: string[];
      /**
       * Final
       * @default false
       */
      final: boolean;
      /**
       * Issues
       * @default []
       */
      issues: components["schemas"]["ContinuityIssue"][];
      /**
       * @description discriminator enum property added by openapi-typescript
       * @enum {string}
       */
      kind: "continuity";
      /**
       * Llm
       * @default true
       */
      llm: boolean;
      /**
       * Nlp
       * @default {}
       */
      nlp: {
        [key: string]: unknown;
      };
      /**
       * Notes
       * @default
       */
      notes: string;
      /**
       * Rewrite
       * @default false
       */
      rewrite: boolean;
      /**
       * Rewrite On
       * @default
       */
      rewrite_on: components["schemas"]["ReviewMode"] | "";
      /**
       * Suspects
       * @default []
       */
      suspects: string[];
      /**
       * Unshown
       * @default []
       */
      unshown: components["schemas"]["UnshownEvent"][];
      /** @default ok */
      verdict: components["schemas"]["Verdict"];
    };
    /**
     * Core
     * @description The core block as frozen at the cut ``cut`` (the chat's oldest messages left out then): the entries in it, the
     *     revision of each it was written from, and its text.
     */
    Core: {
      /**
       * Cut
       * @default 0
       */
      cut: number;
      /**
       * Ids
       * @default []
       */
      ids: number[];
      /**
       * Revs
       * @default []
       */
      revs: number[];
      /**
       * Text
       * @default
       */
      text: string;
    };
    /** DirectorArc */
    "DirectorArc-Input": {
      /**
       * Central Question
       * @description The central dramatic question of the story
       * @default
       */
      central_question: string;
      /**
       * Milestones
       * @description 4 possible milestones (at most 5), roughly ordered, none requiring a specific player decision; the last is the chapter's climax, which its finale stages: something that can come to the player wherever they are in the chapter's present, never an appointment at a later date or in another place
       */
      milestones?: components["schemas"]["Milestone-Input"][];
      /**
       * Open Questions
       * @description Unresolved mysteries the story can pay off
       */
      open_questions?: string[];
      /**
       * Pacing Notes
       * @default
       */
      pacing_notes: string;
      /**
       * Possible Endings
       * @description 2-4 divergent endings - none is the 'correct' one
       */
      possible_endings?: components["schemas"]["Ending-Input"][];
      /**
       * Premise
       * @default
       */
      premise: string;
      /**
       * Replan Triggers
       * @description Player actions/world changes that should force the arc to be replanned
       */
      replan_triggers?: string[];
      /**
       * Surprises
       * @description 2-4 causally grounded surprise candidates
       */
      surprises?: components["schemas"]["Surprise-Input"][];
      /**
       * Themes
       * @default []
       */
      themes: string[];
    };
    /** DirectorArc */
    "DirectorArc-Output": {
      /**
       * Central Question
       * @description The central dramatic question of the story
       * @default
       */
      central_question: string;
      /**
       * Milestones
       * @description 4 possible milestones (at most 5), roughly ordered, none requiring a specific player decision; the last is the chapter's climax, which its finale stages: something that can come to the player wherever they are in the chapter's present, never an appointment at a later date or in another place
       */
      milestones: components["schemas"]["Milestone-Output"][];
      /**
       * Open Questions
       * @description Unresolved mysteries the story can pay off
       */
      open_questions: string[];
      /**
       * Pacing Notes
       * @default
       */
      pacing_notes: string;
      /**
       * Possible Endings
       * @description 2-4 divergent endings - none is the 'correct' one
       */
      possible_endings: components["schemas"]["Ending-Output"][];
      /**
       * Premise
       * @default
       */
      premise: string;
      /**
       * Replan Triggers
       * @description Player actions/world changes that should force the arc to be replanned
       */
      replan_triggers: string[];
      /**
       * Surprises
       * @description 2-4 causally grounded surprise candidates
       */
      surprises: components["schemas"]["Surprise-Output"][];
      /**
       * Themes
       * @default []
       */
      themes: string[];
    };
    /**
     * DirectorStep
     * @description A director call (``DirectorTurn`` and why it ran); when it was skipped only ``pacing`` is filled.
     */
    DirectorStep: {
      /**
       * Actor Directions
       * @default []
       */
      actor_directions: components["schemas"]["ActorDirection"][];
      /**
       * Arc Revision Reason
       * @default
       */
      arc_revision_reason: string;
      /**
       * Candidates
       * @default []
       */
      candidates: components["schemas"]["CandidateRecord"][];
      /**
       * Chosen Index
       * @default 0
       */
      chosen_index: number;
      /**
       * Enter Character Ids
       * @default []
       */
      enter_character_ids: string[];
      /**
       * Exit Character Ids
       * @default []
       */
      exit_character_ids: string[];
      /**
       * Finale Answers
       * @default []
       */
      finale_answers: string[];
      /**
       * Finale Asker Id
       * @default
       */
      finale_asker_id: string;
      /**
       * Finale Climax
       * @default
       */
      finale_climax: string;
      /**
       * Finale Ending
       * @default
       */
      finale_ending: string;
      /**
       * Floor Beat
       * @default
       */
      floor_beat: string;
      /**
       * @description discriminator enum property added by openapi-typescript
       * @enum {string}
       */
      kind: "director";
      /**
       * Milestone Updates
       * @default []
       */
      milestone_updates: components["schemas"]["MilestoneUpdate"][];
      /**
       * New Milestones
       * @default []
       */
      new_milestones: components["schemas"]["Milestone-Output"][];
      /**
       * New Threads
       * @default []
       */
      new_threads: components["schemas"]["Thread-Output"][];
      /**
       * On Line
       * @default []
       */
      on_line: components["schemas"]["OnLine"][];
      /**
       * Pacing
       * @default
       */
      pacing: string;
      /**
       * Reason
       * @default
       */
      reason: string;
      /**
       * Scene Goal
       * @default
       */
      scene_goal: string;
      /**
       * Urgent Character Ids
       * @default []
       */
      urgent_character_ids: string[];
    };
    /**
     * DroppedMemory
     * @description TASK-055: a memory the lane's checks refused after the repair, kept with the reasons (never shown to a role).
     */
    DroppedMemory: {
      /** Character Id */
      character_id: string;
      /**
       * Reasons
       * @default []
       */
      reasons: string[];
      /** Scene */
      scene: number;
      /**
       * Source Event Ids
       * @default []
       */
      source_event_ids: string[];
      /** Text */
      text: string;
      /** Turn */
      turn: number;
    };
    /**
     * EditRefused
     * @description TASK-117: an edit that ingestion's checks refuse; nothing was written.
     */
    EditRefused: {
      /** Detail */
      detail: string;
      /** Problems */
      problems: string[];
    };
    /** EditRequest */
    EditRequest: {
      /** Text */
      text: string;
    };
    /** EditResult */
    EditResult: {
      /** Entry Id */
      entry_id: number;
    };
    /**
     * EditStep
     * @description TASK-047.8: a message of a chat game edited by the player (later turns are built on the new text).
     */
    EditStep: {
      /**
       * After
       * @default
       */
      after: string;
      /**
       * Before
       * @default
       */
      before: string;
      /**
       * Entry Id
       * @default -1
       */
      entry_id: number;
      /**
       * @description discriminator enum property added by openapi-typescript
       * @enum {string}
       */
      kind: "edit";
    };
    /**
     * EditsDiscarded
     * @description TASK-117: a step's edits dropped.
     */
    EditsDiscarded: {
      /** Discarded */
      discarded: boolean;
      /** Prepared Removed */
      prepared_removed: number;
    };
    /**
     * Elapsed
     * @description TASK-042.2: how much in-world time a beat takes, as the adjudicator labels it; the code gives the minutes
     *     (``scene_clock.STEP_MINUTES``).
     * @enum {string}
     */
    Elapsed: "moments" | "minutes" | "a_while" | "an_hour" | "hours" | "until";
    /**
     * EmptyStep
     * @description A step that recorded nothing (yet): still running, failed, or one with nothing to show.
     */
    EmptyStep: {
      /**
       * @description discriminator enum property added by openapi-typescript
       * @enum {string}
       */
      kind: "empty";
    };
    /**
     * EndedFact
     * @description TASK-072: a fact the closing call ended: which, the event that shows it, and how.
     */
    EndedFact: {
      /** Event */
      event: string;
      /** Fact */
      fact: string;
      /** How */
      how: string;
    };
    /** Ending */
    "Ending-Input": {
      /**
       * Conditions
       * @description What player choices / world states would lead here
       * @default
       */
      conditions: string;
      /**
       * Description
       * @default
       */
      description: string;
      /**
       * Title
       * @default
       */
      title: string;
    };
    /** Ending */
    "Ending-Output": {
      /**
       * Conditions
       * @description What player choices / world states would lead here
       * @default
       */
      conditions: string;
      /**
       * Description
       * @default
       */
      description: string;
      /**
       * Title
       * @default
       */
      title: string;
    };
    /**
     * Endpoint
     * @description A ``[models.<alias>]`` (``name`` the alias), or ``[planner]`` / ``[writer]`` with their stages.
     */
    Endpoint: {
      /** Fields */
      fields: components["schemas"]["Field"][];
      /** Name */
      name: string;
      /**
       * Original
       * @default
       */
      original: string;
      /**
       * Roles
       * @default []
       */
      roles: components["schemas"]["RoleRow"][];
    };
    /**
     * EndpointInfo
     * @description One model as shown in the GUI (``LLMClient.describe``).
     */
    EndpointInfo: {
      /** Context */
      context: number | null;
      /** Context Low */
      context_low: boolean;
      /** Context Source */
      context_source: string;
      /** Model */
      model: string;
      /** Recommended Context */
      recommended_context: number;
      /** Source */
      source: string;
    };
    /**
     * Entity
     * @description TASK-035: one place, thing or faction of the story, with every name it goes by. Characters are entities by
     *     their ids (``ids.cast``) and are not repeated here.
     */
    Entity: {
      /**
       * Aliases
       * @default []
       */
      aliases: string[];
      /**
       * Arrived Turn
       * @default -1
       */
      arrived_turn: number;
      /**
       * Away Minutes
       * @default -1
       */
      away_minutes: number;
      /**
       * Description
       * @default
       */
      description: string;
      /**
       * First Turn
       * @default 0
       */
      first_turn: number;
      /**
       * Gone
       * @default
       */
      gone: string;
      /** Id */
      id: string;
      kind: components["schemas"]["EntityKind"];
      /**
       * Last Turn
       * @default 0
       */
      last_turn: number;
      /**
       * Left Minute
       * @default -1
       */
      left_minute: number;
      /**
       * Links
       * @default []
       */
      links: components["schemas"]["PlaceLink"][];
      /**
       * Listed Ids
       * @default []
       */
      listed_ids: string[];
      /** Name */
      name: string;
      /**
       * Note
       * @default
       */
      note: string;
      /**
       * Parent Id
       * @default
       */
      parent_id: string;
      /**
       * Previous Visit
       * @default -1
       */
      previous_visit: number;
      /** @default play */
      source: components["schemas"]["EntitySource"];
      /**
       * Thing Ids
       * @default []
       */
      thing_ids: string[];
      /**
       * Visited Turn
       * @default -1
       */
      visited_turn: number;
    };
    /**
     * EntityKind
     * @description What an entity of the registry is (TASK-035): one kind never matches another.
     * @enum {string}
     */
    EntityKind: "character" | "place" | "item" | "faction";
    /**
     * EntitySource
     * @description Where an entity of the registry came from.
     * @enum {string}
     */
    EntitySource: "card" | "play";
    /**
     * EntryView
     * @description One transcript entry. 0.1.0's narration and dialogue entries come as prose.
     */
    EntryView: {
      /** Id */
      id: number;
      /**
       * Kind
       * @enum {string}
       */
      kind: "player" | "prose" | "chapter" | "system" | "step";
      /** Seq */
      seq: number;
      /** Speaker Ids */
      speaker_ids: string[];
      step: components["schemas"]["StepView"] | null;
      /** Streaming */
      streaming: boolean;
      /** Text */
      text: string;
      /** Turn */
      turn: number;
    };
    /** ErrorDetail */
    ErrorDetail: {
      /** Detail */
      detail: string;
    };
    /**
     * EventOrigin
     * @description Where a seed event comes from.
     * @enum {string}
     */
    EventOrigin: "card" | "derived";
    /** EventRecord */
    EventRecord: {
      /**
       * Actor Ids
       * @default []
       */
      actor_ids: string[];
      /**
       * Description
       * @default
       */
      description: string;
      /** Id */
      id: string;
      /**
       * Location
       * @default
       */
      location: string;
      /**
       * Place Id
       * @default
       */
      place_id: string;
      /**
       * Public
       * @default true
       */
      public: boolean;
      /**
       * Scene
       * @default 0
       */
      scene: number;
      /** @default physical */
      scope: components["schemas"]["EventScope"];
      /** @default gm */
      source: components["schemas"]["EventSource"];
      /**
       * Turn
       * @default 0
       */
      turn: number;
      /**
       * Witness Ids
       * @default []
       */
      witness_ids: string[];
    };
    /**
     * EventScope
     * @description TASK-058: why an event is known only to some (RES-008 §3.2). A public event is always physical.
     * @enum {string}
     */
    EventScope: "physical" | "confidential";
    /**
     * EventSource
     * @description Who put an event in the ledger.
     * @enum {string}
     */
    EventSource: "seed" | "player" | "npc" | "gm" | "reveal";
    /**
     * FactRecord
     * @description TASK-056 (RES-006 §6): one lasting fact an accepted event established, written by the record lane's chronicler
     *     and checked in code (``facts``). The log is in the save, appended to in ledger order and keyed by the event, so undo,
     *     swipes and forks cut it with the state. Who holds it is never stored: it is whoever knows ``event_id``
     *     (``game.knowledge``), so a character who missed the event that ends or replaces it still holds this version.
     */
    FactRecord: {
      /**
       * Closed By
       * @default
       */
      closed_by: string;
      /** Event Id */
      event_id: string;
      /** Id */
      id: string;
      /**
       * Kind
       * @default established
       * @enum {string}
       */
      kind: "established" | "claim" | "ends";
      /**
       * Object Id
       * @default
       */
      object_id: string;
      /** Predicate */
      predicate: string;
      /**
       * Provenance
       * @default saw
       * @enum {string}
       */
      provenance: "saw" | "told_by" | "inferred";
      /**
       * Speaker
       * @default
       */
      speaker: string;
      /**
       * Subject Id
       * @default
       */
      subject_id: string;
      /**
       * Subject Name
       * @default
       */
      subject_name: string;
      /**
       * Text
       * @default
       */
      text: string;
      /**
       * Valid From
       * @default 0
       */
      valid_from: number;
      /** Valid To */
      valid_to: number | null;
      /**
       * Value
       * @default
       */
      value: string;
    };
    /**
     * FactSource
     * @description Where a character's knowledge comes from.
     * @enum {string}
     */
    FactSource: "card" | "inferred";
    /** FactView */
    FactView: {
      fact: components["schemas"]["FactRecord"];
      /** Holders */
      holders: string[];
    };
    /**
     * FactsShown
     * @description What an actor was shown of the fact store on this call (TASK-067), for the trace viewer.
     */
    FactsShown: {
      /**
       * Asked By
       * @default
       */
      asked_by: string;
      /**
       * Guarded
       * @default []
       */
      guarded: components["schemas"]["LeftOut"][];
      /**
       * Listed
       * @default []
       */
      listed: string[];
      /**
       * Over Ceiling
       * @default []
       */
      over_ceiling: string[];
      /**
       * Shown
       * @default []
       */
      shown: string[];
      /**
       * Similarity
       * @default {}
       */
      similarity: {
        [key: string]: number;
      };
    };
    /**
     * Feasibility
     * @enum {string}
     */
    Feasibility: "ok" | "questionable" | "impossible";
    /** Field */
    Field: {
      /**
       * Choices
       * @default []
       */
      choices: string[];
      /** Default */
      default?: unknown;
      /** Hint */
      hint: string;
      /**
       * Is Set
       * @default false
       */
      is_set: boolean;
      /** Key */
      key: string;
      /**
       * Kind
       * @enum {string}
       */
      kind: "bool" | "int" | "float" | "str" | "choice" | "list" | "json" | "secret";
      /** Value */
      value?: unknown;
    };
    /**
     * FinaleAnswer
     * @description What the player did with the chapter's question on a finale turn (the adjudicator labels it).
     * @enum {string}
     */
    FinaleAnswer: "none" | "decided" | "refused" | "deferred";
    /**
     * FinaleMove
     * @description What a beat changes in a finale whose climax is open (the director labels it, ``director_problems`` checks).
     * @enum {string}
     */
    FinaleMove: "none" | "question" | "consequence" | "opposition" | "stakes";
    /**
     * FinaleRead
     * @description What the player did with the finale's open question on one turn, read in a call of its own (0.4.x finale
     *     play-through, fifth run: one line in the adjudicator's prompt labelled a plain refusal none in 5 of 11 games).
     */
    FinaleRead: {
      /**
       * @description decided / refused = they answered the question this turn; deferred = they put it off; none = not yet
       * @default none
       */
      answer: components["schemas"]["FinaleAnswer"];
      /**
       * Matches
       * @description With decided or refused: which of the answers put it is, as worded there, or 'their own' for an answer of the player's own (a refusal that was not among them included). Else empty
       * @default
       */
      matches: string;
      /**
       * Words
       * @description With decided, refused or deferred: the player's words or act that give it, quoted short from THE PLAYER'S INPUT. Else empty
       * @default
       */
      words: string;
    };
    /**
     * FloorPlayed
     * @description TASK-045: the accepted event that plays what a gauge's floor means (``gauges.apply_played`` logs it).
     */
    FloorPlayed: {
      /**
       * Event
       * @description The accepted event of this beat that plays what its floor means, copied word for word from accepted_events above
       * @default
       */
      event: string;
      /**
       * Id
       * @description The gauge's id, as listed under GAUGES (e.g. 'o2')
       * @default
       */
      id: string;
    };
    /** ForkRequest */
    ForkRequest: {
      /** Turn */
      turn?: number | null;
    };
    /** ForkResult */
    ForkResult: {
      /** Game Id */
      game_id: string;
      /** Turn */
      turn: number;
    };
    /** GameCreated */
    GameCreated: {
      /** Game Id */
      game_id: string;
    };
    /**
     * GameFacts
     * @description The fact store's views for the side panel: what holds now, what each character holds, who holds an old
     *     version, and what the checks refused.
     */
    GameFacts: {
      /** Held */
      held: {
        [key: string]: components["schemas"]["HeldFact"][];
      };
      /** Now */
      now: components["schemas"]["FactView"][];
      /** Outdated */
      outdated: components["schemas"]["OutdatedFact"][];
      /** Refused */
      refused: components["schemas"]["RefusedFact"][];
    };
    /**
     * GameMode
     * @description TASK-047.1: how a game is played, chosen when it is created.
     * @enum {string}
     */
    GameMode: "staged" | "chat";
    /** GameSummary */
    GameSummary: {
      /** Card Id */
      card_id: string;
      /** Created At */
      created_at: string;
      /** Game Id */
      game_id: string;
      /** Player Name */
      player_name: string;
      /** Title */
      title: string;
      /** Turn */
      turn: number;
      /** Updated */
      updated: number;
    };
    /** GameUsage */
    GameUsage: {
      /** Models */
      models: components["schemas"]["UsageRow"][];
      /**
       * Replayed
       * @default 0
       */
      replayed: number;
      /** Stages */
      stages: components["schemas"]["UsageRow"][];
      total: components["schemas"]["UsageRow"];
    };
    /**
     * GameView
     * @description A game as it changed since ``since``: the entries changed since then (all of them when ``full``).
     *
     *     ``GET /api/games/{id}`` returns one; ``GET /api/games/{id}/events`` streams one per change.
     */
    GameView: {
      base: components["schemas"]["BaseView"] | null;
      /** Busy */
      busy: boolean;
      /** Current Step */
      current_step: string;
      /** Entries */
      entries: components["schemas"]["EntryView"][];
      /** Epoch */
      epoch: number;
      /** Fork Turns */
      fork_turns: number[] | null;
      /** Full */
      full: boolean;
      /** Game Id */
      game_id: string;
      models: components["schemas"]["ModelsInfo"];
      /** Opening Missing */
      opening_missing: boolean;
      /** Player Portrait */
      player_portrait: boolean | null;
      readout: components["schemas"]["Readout"] | null;
      /** Seq */
      seq: number;
      world: components["schemas"]["GameWorld"] | null;
    };
    /**
     * GameWorld
     * @description Everything about a game except its ingested base and its transcript: what clients see as its world.
     */
    GameWorld: {
      /**
       * Actor Directions
       * @default {}
       */
      actor_directions: {
        [key: string]: string;
      };
      arc: components["schemas"]["DirectorArc-Output"];
      /**
       * Arc Revisions
       * @default []
       */
      arc_revisions: components["schemas"]["ArcRevision"][];
      /** @default active */
      arc_state: components["schemas"]["ArcState"];
      /**
       * Asks
       * @default {}
       */
      asks: {
        [key: string]: components["schemas"]["AskItem"][];
      };
      /**
       * Asks Due
       * @default false
       */
      asks_due: boolean;
      /**
       * Asks Failed Turn
       * @default -1
       */
      asks_failed_turn: number;
      /**
       * Asks Turn
       * @default -1
       */
      asks_turn: number;
      /**
       * Avoid Phrases
       * @default []
       */
      avoid_phrases: string[];
      /**
       * Beat History
       * @default []
       */
      beat_history: components["schemas"]["BeatKind"][];
      /** @default in_progress */
      beat_status: components["schemas"]["BeatStatus"];
      /**
       * Beat Turn
       * @default 0
       */
      beat_turn: number;
      /**
       * Busy
       * @default false
       */
      busy: boolean;
      calendar: components["schemas"]["CardCalendar-Output"] | null;
      /**
       * Calendar Day
       * @default 0
       */
      calendar_day: number;
      /**
       * Calendar Played
       * @default {}
       */
      calendar_played: {
        [key: string]: number;
      };
      /**
       * Came Out
       * @default []
       */
      came_out: components["schemas"]["CameOut"][];
      /**
       * Card First Mes
       * @default
       */
      card_first_mes: string;
      /** Card Id */
      card_id: string;
      /**
       * Chapter
       * @default 1
       */
      chapter: number;
      /**
       * Chapter First Beat
       * @default 0
       */
      chapter_first_beat: number;
      /**
       * Chapter First Scene
       * @default 0
       */
      chapter_first_scene: number;
      /**
       * Chapter Start Turn
       * @default 0
       */
      chapter_start_turn: number;
      /**
       * Chapter Title
       * @default
       */
      chapter_title: string;
      /**
       * Chapters
       * @default []
       */
      chapters: components["schemas"]["Chapter"][];
      chat: components["schemas"]["ChatState"] | null;
      /** Climax Answers */
      climax_answers: string[];
      /**
       * Climax Location
       * @default
       */
      climax_location: string;
      /**
       * Climax Put Turn
       * @default 0
       */
      climax_put_turn: number;
      /**
       * Climax Resolved Turn
       * @default 0
       */
      climax_resolved_turn: number;
      /**
       * Climax Restaged Turn
       * @default 0
       */
      climax_restaged_turn: number;
      clock: components["schemas"]["SceneClock"] | null;
      /**
       * Created At
       * @default
       */
      created_at: string;
      current_beat: components["schemas"]["BeatCandidate"] | null;
      /**
       * Current Step
       * @default
       */
      current_step: string;
      direction: components["schemas"]["StoryDirection"] | null;
      /**
       * Dropped Memories
       * @default []
       */
      dropped_memories: components["schemas"]["DroppedMemory"][];
      /**
       * Entities
       * @default []
       */
      entities: components["schemas"]["Entity"][];
      /**
       * Entity Merges
       * @default {}
       */
      entity_merges: {
        [key: string]: string;
      };
      /**
       * Epoch
       * @default 0
       */
      epoch: number;
      /**
       * Extras
       * @default []
       */
      extras: components["schemas"]["CharacterRecord-Output"][];
      /**
       * Facts
       * @default []
       */
      facts: components["schemas"]["FactRecord"][];
      /**
       * Facts Due
       * @default []
       */
      facts_due: string[];
      /**
       * Finale Ending
       * @default
       */
      finale_ending: string;
      /**
       * Finale Reads
       * @default {}
       */
      finale_reads: {
        [key: string]: components["schemas"]["FinaleRead"];
      };
      /**
       * Finale Staged
       * @default false
       */
      finale_staged: boolean;
      /**
       * Finale Turn
       * @default 0
       */
      finale_turn: number;
      /**
       * Force Director
       * @default true
       */
      force_director: boolean;
      /** Game Id */
      game_id: string;
      /**
       * Gauge Alerts
       * @default []
       */
      gauge_alerts: string[];
      /**
       * Gauge Log
       * @default []
       */
      gauge_log: components["schemas"]["GaugeChange"][];
      gauges: components["schemas"]["Gauges"] | null;
      /**
       * Greeting
       * @default 0
       */
      greeting: number;
      /**
       * Inventory
       * @default []
       */
      inventory: components["schemas"]["CarriedItem"][];
      /**
       * Kept Choices
       * @default []
       */
      kept_choices: components["schemas"]["KeptChoice"][];
      /**
       * Knowledge
       * @default {}
       */
      knowledge: {
        [key: string]: string[];
      };
      last_action: components["schemas"]["LastAction"] | null;
      /**
       * Last Advance Turn
       * @default 0
       */
      last_advance_turn: number;
      /**
       * Last Arc Turn
       * @default 0
       */
      last_arc_turn: number;
      /**
       * Last Director Turn
       * @default -100
       */
      last_director_turn: number;
      /**
       * Last Milestone Turn
       * @default 0
       */
      last_milestone_turn: number;
      /**
       * Last Seen
       * @default {}
       */
      last_seen: {
        [key: string]: string;
      };
      /**
       * Ledger
       * @default []
       */
      ledger: components["schemas"]["EventRecord"][];
      /**
       * Memories
       * @default []
       */
      memories: components["schemas"]["MemoryRecord"][];
      /**
       * Milestone Active Since
       * @default {}
       */
      milestone_active_since: {
        [key: string]: number;
      };
      /**
       * Milestone Status
       * @default {}
       */
      milestone_status: {
        [key: string]: components["schemas"]["MilestoneStatus"];
      };
      /** @default staged */
      mode: components["schemas"]["GameMode"];
      /**
       * Npc State
       * @default {}
       */
      npc_state: {
        [key: string]: components["schemas"]["NPCRuntime"];
      };
      /**
       * On Line
       * @default {}
       */
      on_line: {
        [key: string]: string;
      };
      /**
       * Ooc Hold
       * @default
       */
      ooc_hold: string;
      /**
       * Ooc Hold Turn
       * @default 0
       */
      ooc_hold_turn: number;
      /**
       * Ooc Notes
       * @default []
       */
      ooc_notes: string[];
      /**
       * Ooc Scene Notes
       * @default []
       */
      ooc_scene_notes: string[];
      /**
       * Pending Acts
       * @default []
       */
      pending_acts: components["schemas"]["PendingRecord"][];
      /**
       * Pending Ooc
       * @default
       */
      pending_ooc: string;
      /**
       * Planned Entries
       * @default []
       */
      planned_entries: components["schemas"]["PlannedEntry"][];
      play_layer: components["schemas"]["PlayLayer"];
      player: components["schemas"]["PlayerProfile-Output"];
      /**
       * Pressure History
       * @default []
       */
      pressure_history: components["schemas"]["Pressure"][];
      /**
       * Record Due
       * @default []
       */
      record_due: number[];
      /**
       * Refused Facts
       * @default []
       */
      refused_facts: components["schemas"]["RefusedFact"][];
      /** Run Id */
      run_id: string;
      scene: components["schemas"]["SceneSnapshot-Output"];
      /**
       * Scene Index
       * @default 0
       */
      scene_index: number;
      /**
       * Scene Start Turn
       * @default 0
       */
      scene_start_turn: number;
      /**
       * Scene Summaries
       * @default []
       */
      scene_summaries: string[];
      /**
       * Seed Facts Queued
       * @default false
       */
      seed_facts_queued: boolean;
      /**
       * Seq
       * @default 0
       */
      seq: number;
      /**
       * Shelved Threads
       * @default []
       */
      shelved_threads: string[];
      /**
       * Struck Events
       * @default []
       */
      struck_events: components["schemas"]["StruckEvent"][];
      /**
       * Swipe Count
       * @default 1
       */
      swipe_count: number;
      /**
       * Swipe Index
       * @default 0
       */
      swipe_index: number;
      /**
       * Thread Moved
       * @default {}
       */
      thread_moved: {
        [key: string]: number;
      };
      /**
       * Thread Status
       * @default {}
       */
      thread_status: {
        [key: string]: components["schemas"]["ThreadStatus"];
      };
      /**
       * Threads
       * @default []
       */
      threads: components["schemas"]["Thread-Output"][];
      /**
       * Title
       * @default
       */
      title: string;
      /**
       * Turn
       * @default 0
       */
      turn: number;
      /**
       * Turn Summaries
       * @default {}
       */
      turn_summaries: {
        [key: string]: string;
      };
      /**
       * Used Surprise Ids
       * @default []
       */
      used_surprise_ids: string[];
      /**
       * Version
       * @default 0.6.25
       */
      version: string;
    };
    /**
     * GaugeChange
     * @description TASK-036: one entry of a gauge's log; the value is a fold over the log (``gauges.value``). TASK-045: an entry
     *     ``played`` changes nothing: it records the accepted event that played what the gauge's floor means.
     */
    GaugeChange: {
      /**
       * Cause
       * @default
       */
      cause: string;
      /**
       * Clamped
       * @default false
       */
      clamped: boolean;
      /**
       * Delta
       * @default 0
       */
      delta: number;
      /**
       * Event Id
       * @default
       */
      event_id: string;
      /** Gauge Id */
      gauge_id: string;
      /** Set To */
      set_to: number | null;
      source: components["schemas"]["GaugeSource"];
      step: components["schemas"]["GaugeStep"] | null;
      /** Turn */
      turn: number;
    };
    /**
     * GaugeChangeRequest
     * @description TASK-036: a change of one of the card's gauges, labelled by the adjudicator; the engine gives the amount.
     */
    GaugeChangeRequest: {
      /**
       * @description down or up
       * @default down
       */
      direction: components["schemas"]["GaugeDirection"];
      /**
       * Event
       * @description The accepted event of this beat that causes it, copied word for word from accepted_events above
       * @default
       */
      event: string;
      /**
       * Id
       * @description The gauge's id, as listed under GAUGES (e.g. 'o2')
       * @default
       */
      id: string;
      /**
       * @description small = a slight change; moderate = a clear one; major = a sharp one (a single cause at its worst)
       * @default small
       */
      step: components["schemas"]["GaugeStep"];
    };
    /**
     * GaugeDef
     * @description TASK-036: a number the game keeps (O₂ on The Orison), declared at ingestion from the card's status line.
     */
    GaugeDef: {
      direction: components["schemas"]["GaugeDirection"] | null;
      /**
       * Driver
       * @default
       */
      driver: string;
      /** Id */
      id: string;
      /** Label */
      label: string;
      /**
       * Maximum
       * @default 100
       */
      maximum: number;
      /**
       * Measures
       * @default
       */
      measures: string;
      /**
       * Minimum
       * @default 0
       */
      minimum: number;
      /**
       * Perceived By
       * @default []
       */
      perceived_by: string[];
      /**
       * Removed
       * @default false
       */
      removed: boolean;
      /**
       * Thresholds
       * @default []
       */
      thresholds: components["schemas"]["GaugeThreshold-Output"][];
      /**
       * Unit
       * @default
       */
      unit: string;
    };
    /**
     * GaugeDirection
     * @enum {string}
     */
    GaugeDirection: "down" | "up";
    /**
     * GaugeEdit
     * @description TASK-036: the player's edit of one of the card's gauges.
     */
    GaugeEdit: {
      /**
       * Note
       * @default
       */
      note: string;
      /** Value */
      value?: number | null;
    };
    /** GaugeEdited */
    GaugeEdited: {
      /** Change */
      change: string;
    };
    /** GaugeReadout */
    GaugeReadout: {
      /**
       * At Floor
       * @default false
       */
      at_floor: boolean;
      /**
       * Away
       * @default
       */
      away: string;
      /**
       * Floor Open
       * @default false
       */
      floor_open: boolean;
      /** Id */
      id: string;
      in_force: components["schemas"]["GaugeThreshold-Output"] | null;
      /**
       * Place Id
       * @default
       */
      place_id: string;
      /** Shown */
      shown: string;
      /** Value */
      value: number | null;
    };
    /**
     * GaugeRuleCheck
     * @description TASK-036 (EXP-079): the adjudicator's verdict on one gauge's rule this beat; the engine makes the step.
     */
    GaugeRuleCheck: {
      /**
       * Event
       * @description If it happened: the accepted event of this beat that shows the cause, copied word for word from accepted_events above. Empty if not
       * @default
       */
      event: string;
      /**
       * Happened
       * @description Does the rule's cause happen in this beat? Judge it as the rule's subject would take what is said and done in this beat, not by whether the prose already shows the gauge move
       * @default
       */
      happened: boolean;
      /**
       * Id
       * @description The gauge's id, as listed under GAUGES (e.g. 'o2')
       * @default
       */
      id: string;
      /**
       * @description If it happened: small = slightly; moderate = clearly; major = the cause at its worst
       * @default small
       */
      step: components["schemas"]["GaugeStep"];
    };
    /**
     * GaugeSource
     * @description Who wrote a change of a gauge (``gauges.write``, the one write path).
     * @enum {string}
     */
    GaugeSource: "start" | "adjudicator" | "player" | "removed" | "played";
    /**
     * GaugeStep
     * @description How big a change of a gauge is: the adjudicator labels it, the gauge's definition gives the amount.
     * @enum {string}
     */
    GaugeStep: "small" | "moderate" | "major";
    /** GaugeThreshold */
    "GaugeThreshold-Input": {
      /**
       * At
       * @description The value at which it takes hold, a number in the gauge's range (for a gauge that falls: it holds at this value and below)
       * @default 0
       */
      at: number;
      /**
       * Direction
       * @description One short line on what it changes in the story while it holds, in the card's terms ('the air is thin: breath comes short, speech is short')
       * @default
       */
      direction: string;
    };
    /** GaugeThreshold */
    "GaugeThreshold-Output": {
      /**
       * At
       * @description The value at which it takes hold, a number in the gauge's range (for a gauge that falls: it holds at this value and below)
       * @default 0
       */
      at: number;
      /**
       * Direction
       * @description One short line on what it changes in the story while it holds, in the card's terms ('the air is thin: breath comes short, speech is short')
       * @default
       */
      direction: string;
    };
    /**
     * Gauges
     * @description TASK-036: the game's gauges, the card's status line they are shown in, and the card's sentences about it
     *     (which the engine's prompts leave out of the card's style directives: the engine writes the line).
     */
    Gauges: {
      /**
       * Card Sentences
       * @default []
       */
      card_sentences: string[];
      /**
       * Defs
       * @default []
       */
      defs: components["schemas"]["GaugeDef"][];
      /**
       * Format
       * @default
       */
      format: string;
    };
    /**
     * GoalEnd
     * @description TASK-092: how a card goal is over, as the close's play-layer call marks it (``state.PlayLayer``).
     * @enum {string}
     */
    GoalEnd: "met" | "impossible";
    /**
     * GoalMark
     * @description TASK-092: a card goal the story has met or made impossible, and the turn that shows it.
     */
    GoalMark: {
      how: components["schemas"]["GoalEnd"];
      /** Turn */
      turn: number;
    };
    /** Goals */
    "Goals-Input": {
      /**
       * Immediate
       * @description What they want right now / in the opening scene
       */
      immediate?: string[];
      /**
       * Long Term
       * @description Deeper ambitions or needs
       */
      long_term?: string[];
    };
    /** Goals */
    "Goals-Output": {
      /**
       * Immediate
       * @description What they want right now / in the opening scene
       */
      immediate: string[];
      /**
       * Long Term
       * @description Deeper ambitions or needs
       */
      long_term: string[];
    };
    /** HTTPValidationError */
    HTTPValidationError: {
      /** Detail */
      detail?: components["schemas"]["ValidationError"][];
    };
    /**
     * HeldFact
     * @description A fact as one character holds it: ``current`` (it holds), ``outdated`` (replaced or ended by an event the
     *     character does not know: it still believes it) or ``past`` (it knows the fact no longer holds).
     */
    HeldFact: {
      closed_by: components["schemas"]["FactRecord"] | null;
      fact: components["schemas"]["FactRecord"];
      /**
       * Status
       * @enum {string}
       */
      status: "current" | "outdated" | "past";
    };
    /** IngestRequest */
    IngestRequest: {
      /** Card Ids */
      card_ids?: string[] | null;
      /**
       * Force Refresh
       * @default false
       */
      force_refresh: boolean;
      player: components["schemas"]["PlayerProfile-Input"];
      /** Player Slug */
      player_slug?: string | null;
      /** Run Id */
      run_id?: string | null;
    };
    /**
     * IngestStage
     * @description The ingestion pipeline's stages, in order (``analyze`` and ``characters`` are cached per card).
     * @enum {string}
     */
    IngestStage: "parse" | "analyze" | "characters" | "player" | "director" | "validate";
    /** IngestStarted */
    IngestStarted: {
      /** Added To Run */
      added_to_run: boolean;
      /** Job Id */
      job_id: string;
      /** Run Id */
      run_id: string;
    };
    /**
     * IngestStatus
     * @enum {string}
     */
    IngestStatus: "pending" | "running" | "done" | "cached" | "error" | "skipped";
    /** InterpreterStep */
    InterpreterStep: {
      /**
       * Addressed Character Ids
       * @description ids of characters the player speaks to directly
       */
      addressed_character_ids: string[];
      /**
       * Asks Act Of Ids
       * @description ids of characters the player, in character, asks or presses in this input for an act of their own now: to tell or disclose something, name it, decide, answer, permit or give ('Name the favour', 'Approve the deposit in writing', 'Say go'). Not small talk, not a question about what they see. Empty if none.
       */
      asks_act_of_ids: string[];
      /**
       * Bluffs
       * @description Claims the player makes in their spoken words about their own character (what they carry, who they are, their past) that contradict what the player has established: the player profile, what they stated or did earlier, or what this input establishes outside their spoken words (an action, a hidden action, a thought, an OOC note). What the narrator or NPCs said about the player, and unconfirmed items, establish nothing. Each as 'claims ... — the truth: ...'. Empty if none.
       */
      bluffs: string[];
      /**
       * @description discriminator enum property added by openapi-typescript
       * @enum {string}
       */
      kind: "interpreter";
      /**
       * Leaves Scene
       * @default false
       */
      leaves_scene: boolean;
      /**
       * Lets Time Pass
       * @description true if the player chooses to wait, rest, sleep or sit something out until a later time ('I wait for dawn', 'we watch the stone until first light'); false for a pause within the moment
       * @default false
       */
      lets_time_pass: boolean;
      /**
       * @description minor = small talk / small gesture; material = changes relationships, plans, resources or a thread; scene_change = leaves, travels or skips time
       * @default minor
       */
      materiality: components["schemas"]["Materiality"];
      /**
       * New People
       * @description Named people the input brings in who are neither in the cast nor introduced in play yet (refer to them by name in the id fields). Empty if none.
       */
      new_people: components["schemas"]["NewPerson"][];
      /**
       * Observable By Npcs
       * @description What EVERY present character can perceive: speech said aloud verbatim + visible actions; exclude whispers, hidden actions and thoughts
       * @default
       */
      observable_by_npcs: string;
      /**
       * Ooc For Now
       * @description steer only: true when the remark is about the present moment ('it's Thursday', 'she has classes today'), false for a lasting wish about the story ('make her less clingy')
       * @default false
       */
      ooc_for_now: boolean;
      /**
       * Ooc Hold
       * @description steer only: true when the remark asks the story to slow down, stay with a moment, or hold off what is coming ('slow down, I want a quiet moment with her', 'let me just enjoy the drive')
       * @default false
       */
      ooc_hold: boolean;
      /**
       * Ooc Note
       * @description Any out-of-character remark from the player (e.g. in (( )) or [ ]), else empty
       * @default
       */
      ooc_note: string;
      /**
       * @description What the OOC remark asks for: end_chapter = finish the chapter/arc here; end_scene = wrap up this scene; skip_time = jump ahead in time; steer = any other wish about the story; none = no OOC remark
       * @default none
       */
      ooc_request: components["schemas"]["OOCRequest"];
      /**
       * Pending Acts
       * @description Acts the player only announces, makes conditional, proposes, asks leave for or offers, and does not do in this input ('I'll check the safe', 'if he lies, I leave', 'shall we go up?', 'may I hold it?'), with the OPEN ACTS still pending (drop one the player now does, drops or that no longer applies). Not what they do now: that is physical_actions. Empty if none.
       */
      pending_acts: components["schemas"]["PendingAct"][];
      /**
       * Physical Actions
       * @description Actions the player attempts, as stated
       */
      physical_actions: string[];
      /**
       * Private Speech
       * @description Words the player whispers, writes or shows privately to someone, verbatim (only private_to_ids perceive them; others at most see that something was whispered, in observable_by_npcs). Empty if none.
       * @default
       */
      private_speech: string;
      /**
       * Private To Ids
       * @description ids of the characters who perceive private_speech
       */
      private_to_ids: string[];
      /**
       * Proposed Events
       * @description World changes the player attempts, each judged for feasibility
       */
      proposed_events: components["schemas"]["ProposedEvent"][];
      /**
       * Releases Hold
       * @description only while a HELD MOMENT is shown: true when this input moves on from it (the player starts something new, asks what happens next, goes somewhere, or says to go on); false while they stay in the moment
       * @default false
       */
      releases_hold: boolean;
      /**
       * Speech
       * @description What the player says aloud for everyone present, verbatim (empty if nothing; whispers go to private_speech)
       * @default
       */
      speech: string;
      /**
       * Summary
       * @description One-sentence neutral summary of what the player does/says
       * @default
       */
      summary: string;
      /**
       * Target Ids
       * @description ids of characters the player's actions are aimed at
       */
      target_ids: string[];
    };
    /**
     * IssueKind
     * @description A continuity problem the editor found in the prose.
     * @enum {string}
     */
    IssueKind:
      | "invented_fact"
      | "contradiction"
      | "player_agency"
      | "secret_leak"
      | "missing_moment"
      | "wrong_speaker"
      | "pov_leak"
      | "other";
    /** JobStatus */
    JobStatus: {
      /** Cancelled */
      cancelled: boolean;
      /** Done */
      done: boolean;
      /** Error */
      error: string | null;
      /** Job Id */
      job_id: string;
      /** Run Id */
      run_id: string;
      /** States */
      states: components["schemas"]["SessionState"][];
    };
    /**
     * KeeperStep
     * @description TASK-048.2: the keeper's call after a reply, and what it changed in the book.
     */
    KeeperStep: {
      /**
       * Added
       * @default []
       */
      added: string[];
      /**
       * Changed
       * @default []
       */
      changed: string[];
      /**
       * Entries
       * @default 0
       */
      entries: number;
      /**
       * @description discriminator enum property added by openapi-typescript
       * @enum {string}
       */
      kind: "keeper";
      /**
       * Model
       * @default
       */
      model: string;
      /**
       * Present
       * @default []
       */
      present: string[];
      /**
       * Refused
       * @default []
       */
      refused: string[];
      /**
       * Turns
       * @default []
       */
      turns: number[];
    };
    /**
     * KeptChoice
     * @description TASK-096: a choice the player made, as the direction call wrote it at the close of its chapter. The engine keeps
     *     it as written: no later call rewrites, reorders or drops it (only ``prompts.capped_choices`` leaves it out).
     */
    KeptChoice: {
      /** Chapter */
      chapter: number;
      /** Choice */
      choice: string;
    };
    /** Knowledge */
    "Knowledge-Input": {
      /**
       * Fact
       * @default
       */
      fact: string;
      /** @default card */
      provenance: components["schemas"]["FactSource"];
    };
    /** Knowledge */
    "Knowledge-Output": {
      /**
       * Fact
       * @default
       */
      fact: string;
      /** @default card */
      provenance: components["schemas"]["FactSource"];
    };
    /** LLMCall */
    LLMCall: {
      /**
       * Attempt
       * @default 1
       */
      attempt: number;
      /**
       * Cached
       * @default false
       */
      cached: boolean;
      /** Cached Tokens */
      cached_tokens: number | null;
      /** Completion Tokens */
      completion_tokens: number | null;
      /**
       * Context Warning
       * @default
       */
      context_warning: string;
      /**
       * Error
       * @default
       */
      error: string;
      /**
       * Fingerprint
       * @default
       */
      fingerprint: string;
      /** First Token S */
      first_token_s: number | null;
      /**
       * Host
       * @default
       */
      host: string;
      /**
       * Label
       * @default
       */
      label: string;
      /**
       * Latency S
       * @default 0
       */
      latency_s: number;
      /**
       * Messages
       * @default []
       */
      messages: {
        [key: string]: unknown;
      }[];
      /**
       * Mode
       * @default
       */
      mode: string;
      /**
       * Model
       * @default
       */
      model: string;
      /**
       * Ok
       * @default false
       */
      ok: boolean;
      /**
       * Params
       * @default {}
       */
      params: {
        [key: string]: unknown;
      };
      /**
       * Pending
       * @default false
       */
      pending: boolean;
      /** Prompt Tokens */
      prompt_tokens: number | null;
      /**
       * Raw Response
       * @default
       */
      raw_response: string;
      /**
       * Reasoning
       * @default
       */
      reasoning: string;
      /**
       * Reasoning Estimated
       * @default false
       */
      reasoning_estimated: boolean;
      /** Reasoning Tokens */
      reasoning_tokens: number | null;
      /**
       * Replayed
       * @default false
       */
      replayed: boolean;
      /**
       * Role
       * @default
       */
      role: string;
      /**
       * Served Model
       * @default
       */
      served_model: string;
      /** Stage */
      stage: string;
      /**
       * Thinking
       * @default
       */
      thinking: string;
    };
    /** LastAction */
    LastAction: {
      /**
       * Choice
       * @default
       */
      choice: components["schemas"]["ChapterChoice"] | "";
      /** @default turn */
      kind: components["schemas"]["ActionKind"];
      /**
       * Text
       * @default
       */
      text: string;
    };
    /** LayoutPlace */
    "LayoutPlace-Input": {
      /**
       * Contents
       * @description The card's own words on what is there, copied word for word ('Galley, mess hall and crew quarters.'); else empty
       * @default
       */
      contents: string;
      /**
       * Inside
       * @description The name of the listed place it is part of, when the card puts it in one (the Galley is on Deck 2); else empty
       * @default
       */
      inside: string;
      /**
       * Name
       * @description The place's name exactly as the card writes it ('Deck 2', 'the Galley')
       * @default
       */
      name: string;
      /**
       * Note
       * @description The card's own words about the place that the player does not know at the start (a secret, a hidden truth), copied word for word; else empty
       * @default
       */
      note: string;
      /**
       * Ways
       * @description The ways the card gives from it to other listed places; else empty
       */
      ways?: components["schemas"]["LayoutWay-Input"][];
    };
    /** LayoutPlace */
    "LayoutPlace-Output": {
      /**
       * Contents
       * @description The card's own words on what is there, copied word for word ('Galley, mess hall and crew quarters.'); else empty
       * @default
       */
      contents: string;
      /**
       * Inside
       * @description The name of the listed place it is part of, when the card puts it in one (the Galley is on Deck 2); else empty
       * @default
       */
      inside: string;
      /**
       * Name
       * @description The place's name exactly as the card writes it ('Deck 2', 'the Galley')
       * @default
       */
      name: string;
      /**
       * Note
       * @description The card's own words about the place that the player does not know at the start (a secret, a hidden truth), copied word for word; else empty
       * @default
       */
      note: string;
      /**
       * Ways
       * @description The ways the card gives from it to other listed places; else empty
       */
      ways: components["schemas"]["LayoutWay-Output"][];
    };
    /** LayoutRuling */
    "LayoutRuling-Input": {
      /**
       * Places
       * @description The listed places it is about, by their names as listed in places
       */
      places?: string[];
      /**
       * Ruling
       * @description One short sentence that settles it, naming the places ('The Mill is at the river end of Mill Lane, the Square at the other end')
       * @default
       */
      ruling: string;
    };
    /** LayoutRuling */
    "LayoutRuling-Output": {
      /**
       * Places
       * @description The listed places it is about, by their names as listed in places
       */
      places: string[];
      /**
       * Ruling
       * @description One short sentence that settles it, naming the places ('The Mill is at the river end of Mill Lane, the Square at the other end')
       * @default
       */
      ruling: string;
    };
    /** LayoutWay */
    "LayoutWay-Input": {
      /**
       * How
       * @description The card's words for the way, if it names one ('the spine ladder'); else empty
       * @default
       */
      how: string;
      /**
       * To
       * @description The other place's name, as listed in places
       * @default
       */
      to: string;
    };
    /** LayoutWay */
    "LayoutWay-Output": {
      /**
       * How
       * @description The card's words for the way, if it names one ('the spine ladder'); else empty
       * @default
       */
      how: string;
      /**
       * To
       * @description The other place's name, as listed in places
       * @default
       */
      to: string;
    };
    /** LeftOut */
    LeftOut: {
      /** Fact */
      fact: string;
      /** Reason */
      reason: string;
      /** Span */
      span: string;
    };
    /**
     * LinkState
     * @description TASK-037: how a way from one place to another stands.
     * @enum {string}
     */
    LinkState: "open" | "blocked" | "hidden";
    /** LoreEntry */
    LoreEntry: {
      /**
       * Constant
       * @default false
       */
      constant: boolean;
      /**
       * Content
       * @default
       */
      content: string;
      /**
       * Enabled
       * @default true
       */
      enabled: boolean;
      /** Keys */
      keys: string[];
      /**
       * Name
       * @default
       */
      name: string;
    };
    /** MakeActorRequest */
    MakeActorRequest: {
      /**
       * Brief
       * @default
       */
      brief: string;
    };
    /**
     * Materiality
     * @enum {string}
     */
    Materiality: "minor" | "material" | "scene_change";
    /**
     * MemoryRecord
     * @description TASK-055: what a character carries from a closed scene, written by the record lane from the events it knew of
     *     that scene and checked in code (``memory``). Keyed by the scene and its source events, in the save's memory log.
     */
    MemoryRecord: {
      /**
       * About
       * @default []
       */
      about: string[];
      /** Character Id */
      character_id: string;
      /**
       * Claim By
       * @default
       */
      claim_by: string;
      /** Id */
      id: string;
      /**
       * Importance
       * @default 5
       */
      importance: number;
      /** Scene */
      scene: number;
      /**
       * Source Event Ids
       * @default []
       */
      source_event_ids: string[];
      /** Text */
      text: string;
      /** Turn */
      turn: number;
    };
    /**
     * MemoryTrace
     * @description [memory] recall: the older events recalled for an actor.
     */
    MemoryTrace: {
      /**
       * Candidates
       * @default 0
       */
      candidates: number;
      /**
       * Gave Way
       * @default []
       */
      gave_way: string[];
      /**
       * Ms
       * @default 0
       */
      ms: number;
      /**
       * Recalled
       * @default []
       */
      recalled: string[];
    };
    /** Milestone */
    "Milestone-Input": {
      /**
       * Completion Condition
       * @description Observable condition that marks it reached
       * @default
       */
      completion_condition: string;
      /**
       * Id
       * @description short id, e.g. 'm1'
       * @default
       */
      id: string;
      /**
       * Involved Character Ids
       * @default []
       */
      involved_character_ids: string[];
      /**
       * Preconditions
       * @description State that must hold before this milestone can happen
       */
      preconditions?: string[];
      /**
       * Summary
       * @default
       */
      summary: string;
      /**
       * Thread Ids
       * @default []
       */
      thread_ids: string[];
      /**
       * Title
       * @default
       */
      title: string;
      /**
       * @description main = the card's own matter (its premise, its central relationship, the hook it states): the chapter needs it; minor = a side matter or something the card mentions in passing: it may wait, lapse, or come up at low pressure
       * @default main
       */
      weight: components["schemas"]["MilestoneWeight"];
    };
    /** Milestone */
    "Milestone-Output": {
      /**
       * Completion Condition
       * @description Observable condition that marks it reached
       * @default
       */
      completion_condition: string;
      /**
       * Id
       * @description short id, e.g. 'm1'
       * @default
       */
      id: string;
      /**
       * Involved Character Ids
       * @default []
       */
      involved_character_ids: string[];
      /**
       * Preconditions
       * @description State that must hold before this milestone can happen
       */
      preconditions: string[];
      /**
       * Summary
       * @default
       */
      summary: string;
      /**
       * Thread Ids
       * @default []
       */
      thread_ids: string[];
      /**
       * Title
       * @default
       */
      title: string;
      /**
       * @description main = the card's own matter (its premise, its central relationship, the hook it states): the chapter needs it; minor = a side matter or something the card mentions in passing: it may wait, lapse, or come up at low pressure
       * @default main
       */
      weight: components["schemas"]["MilestoneWeight"];
    };
    /**
     * MilestoneStatus
     * @enum {string}
     */
    MilestoneStatus: "pending" | "active" | "reached" | "abandoned";
    /** MilestoneUpdate */
    MilestoneUpdate: {
      /**
       * Milestone Id
       * @default
       */
      milestone_id: string;
      /**
       * Note
       * @default
       */
      note: string;
      /** @default active */
      status: components["schemas"]["MilestoneStatus"];
    };
    /**
     * MilestoneWeight
     * @description How much a milestone matters to the story the card tells (TASK-020): only main ones are required.
     * @enum {string}
     */
    MilestoneWeight: "main" | "minor";
    /**
     * ModelInfo
     * @description One role's model, and the models its routed stages run on, by stage (TASK-008; only when there are some).
     *     A game's seed step records it, so a replay gives each routed stage the context it was played with.
     */
    ModelInfo: {
      /** Context */
      context: number | null;
      /** Context Low */
      context_low: boolean;
      /** Context Source */
      context_source: string;
      /** Model */
      model: string;
      /** Recommended Context */
      recommended_context: number;
      /** Routes */
      routes?: {
        [key: string]: components["schemas"]["EndpointInfo"];
      };
      /** Source */
      source: string;
    };
    /** ModelsInfo */
    ModelsInfo: {
      planner: components["schemas"]["ModelInfo"];
      /** Single Model */
      single_model: boolean;
      writer: components["schemas"]["ModelInfo"];
    };
    /** ModelsStatus */
    ModelsStatus: {
      models: components["schemas"]["ModelsInfo"];
      roles: components["schemas"]["RolesStatus"];
    };
    /** Moment */
    Moment: {
      /**
       * Does
       * @description What visibly happens or what they do - observable only; the player is 'you', never their name
       * @default
       */
      does: string;
      /**
       * Exact Words
       * @description The NPC's own exact_words from their proposal, copied exactly (the writer uses them as they are and never translates them); else empty
       * @default
       */
      exact_words: string;
      /**
       * Key Phrase
       * @description The NPC's own key_phrase from their proposal, verbatim; else empty (never invent one)
       * @default
       */
      key_phrase: string;
      /**
       * Says
       * @description Gist of what they say, in plain words (the writer voices it); empty if silent
       * @default
       */
      says: string;
      /**
       * Tone
       * @description How it comes across (one or two words)
       * @default
       */
      tone: string;
      /**
       * Who
       * @description character id (a person introduced in play has one too); for an unnamed passer-by a short label ('the archivist'); empty for the world / environment
       * @default
       */
      who: string;
    };
    /** NPCRuntime */
    NPCRuntime: {
      /**
       * Added Turn
       * @default -1
       */
      added_turn: number;
      /**
       * Current Intent
       * @default
       */
      current_intent: string;
      /**
       * Entry Held Chapter
       * @default 0
       */
      entry_held_chapter: number;
      /**
       * Entry Passed
       * @default []
       */
      entry_passed: number[];
      /**
       * Entry Played Turn
       * @default -1
       */
      entry_played_turn: number;
      /**
       * Last Spoke Turn
       * @default -1
       */
      last_spoke_turn: number;
      /**
       * Mood
       * @default
       */
      mood: string;
      /**
       * Promotion Failed Turn
       * @default -1
       */
      promotion_failed_turn: number;
      /**
       * Seen Turns
       * @default []
       */
      seen_turns: number[];
      /**
       * Stance Toward Player
       * @default
       */
      stance_toward_player: string;
      /**
       * Whereabouts
       * @default
       */
      whereabouts: string;
    };
    /** NPCUpdate */
    NPCUpdate: {
      /**
       * Character Id
       * @default
       */
      character_id: string;
      /**
       * Mood
       * @default
       */
      mood: string;
      /**
       * Stance Toward Player
       * @default
       */
      stance_toward_player: string;
    };
    /** NPCView */
    "NPCView-Input": {
      /**
       * Beliefs
       * @description What this character knows or believes about the player. Only what they could plausibly know.
       */
      beliefs?: components["schemas"]["Knowledge-Input"][];
      /**
       * Character Id
       * @description id of the character (from the provided list)
       * @default
       */
      character_id: string;
      /**
       * History With Player
       * @description Shared history, if any ('strangers' is valid)
       * @default
       */
      history_with_player: string;
      /**
       * Stance
       * @description Initial attitude toward the player at story start
       * @default
       */
      stance: string;
    };
    /** NPCView */
    "NPCView-Output": {
      /**
       * Beliefs
       * @description What this character knows or believes about the player. Only what they could plausibly know.
       */
      beliefs: components["schemas"]["Knowledge-Output"][];
      /**
       * Character Id
       * @description id of the character (from the provided list)
       * @default
       */
      character_id: string;
      /**
       * History With Player
       * @description Shared history, if any ('strangers' is valid)
       * @default
       */
      history_with_player: string;
      /**
       * Stance
       * @description Initial attitude toward the player at story start
       * @default
       */
      stance: string;
    };
    /** NamedEntity */
    "NamedEntity-Input": {
      /**
       * Description
       * @description One short line on what it is, as someone who does not know the name would see it (e.g. 'a tavern by the north gate')
       * @default
       */
      description: string;
      /**
       * Name
       * @description The name exactly as the card writes it
       * @default
       */
      name: string;
    };
    /** NamedEntity */
    "NamedEntity-Output": {
      /**
       * Description
       * @description One short line on what it is, as someone who does not know the name would see it (e.g. 'a tavern by the north gate')
       * @default
       */
      description: string;
      /**
       * Name
       * @description The name exactly as the card writes it
       * @default
       */
      name: string;
    };
    /**
     * NarrationStep
     * @description The plan for a passage without a player turn: the opening, a chapter's opening, the epilogue.
     */
    NarrationStep: {
      beat_sheet: components["schemas"]["BeatSheet"];
      /**
       * @description discriminator enum property added by openapi-typescript
       * @enum {string}
       */
      kind: "chapter_opening" | "epilogue" | "opening";
      /**
       * Npc Updates
       * @default []
       */
      npc_updates: components["schemas"]["NPCUpdate"][];
      /**
       * Player Carries
       * @description Openings only: what the player has on them (assumed = true for what only the card or scene implies)
       */
      player_carries: components["schemas"]["CarriedItem"][];
      /**
       * Scene Objects
       * @description Openings only: the notable things in this place now, with their state (not what the player carries). Keep the id in front of a thing the scene lists ('[i4] the planner, closed'); a new thing has none
       */
      scene_objects: string[];
    };
    /** NewGame */
    NewGame: {
      /** Card Id */
      card_id: string;
      /**
       * Greeting
       * @default 0
       */
      greeting: number;
      mode?: components["schemas"]["GameMode"] | null;
      /**
       * Player
       * @default
       */
      player: string;
      /**
       * Run Id
       * @default
       */
      run_id: string;
    };
    /** NewPerson */
    NewPerson: {
      /**
       * Name
       * @description Their name as used in the story (e.g. 'Mrs. Pell')
       * @default
       */
      name: string;
      /**
       * Note
       * @description Who they are, in a few words (e.g. 'Evelyn's housekeeper')
       * @default
       */
      note: string;
    };
    /** NormalizedCard */
    NormalizedCard: {
      /** Alternate Greetings */
      alternate_greetings: string[];
      /** Calendar */
      calendar: {
        [key: string]: unknown;
      } | null;
      /** Card Id */
      card_id: string;
      /** Character Book */
      character_book: components["schemas"]["LoreEntry"][];
      /**
       * Creator
       * @default
       */
      creator: string;
      /**
       * Creator Notes
       * @default
       */
      creator_notes: string;
      /**
       * Depth Prompt
       * @default
       */
      depth_prompt: string;
      /**
       * Depth Prompt Depth
       * @default 4
       */
      depth_prompt_depth: number;
      /**
       * Depth Prompt Role
       * @default system
       */
      depth_prompt_role: string;
      /**
       * Description
       * @default
       */
      description: string;
      /**
       * First Mes
       * @default
       */
      first_mes: string;
      /** Gauges */
      gauges: {
        [key: string]: unknown;
      } | null;
      /**
       * Mes Example
       * @default
       */
      mes_example: string;
      /** Name */
      name: string;
      /**
       * Personality
       * @default
       */
      personality: string;
      /**
       * Post History Instructions
       * @default
       */
      post_history_instructions: string;
      /**
       * Scenario
       * @default
       */
      scenario: string;
      /** Source File */
      source_file: string;
      /** Spec */
      spec: string;
      /**
       * System Prompt
       * @default
       */
      system_prompt: string;
      /** Tags */
      tags: string[];
    };
    /**
     * OOCRequest
     * @description What a player's out-of-character remark asks for.
     * @enum {string}
     */
    OOCRequest: "none" | "end_chapter" | "end_scene" | "skip_time" | "steer";
    /**
     * OnLine
     * @description TASK-122: a person heard in the scene through a call, a hail, a comm, a message or a screen, not here in body.
     */
    OnLine: {
      /**
       * Character Id
       * @default
       */
      character_id: string;
      /**
       * How
       * @description how they are heard, in a few words, with where they are if the story has said it ('on the claim channel from the Halcyon Dry', 'on Ha-eun's phone, on speaker', 'on the comm from the bridge')
       * @default
       */
      how: string;
    };
    /**
     * OnlineStatus
     * @enum {string}
     */
    OnlineStatus: "ok" | "auth_error" | "unreachable" | "error";
    /**
     * OutcomeStep
     * @description How the chapter ended, written from the finale's record when the chapter ends.
     */
    OutcomeStep: {
      /**
       * @description discriminator enum property added by openapi-typescript
       * @enum {string}
       */
      kind: "outcome";
      /**
       * Outcome
       * @default
       */
      outcome: string;
      /**
       * Provisional
       * @default
       */
      provisional: string;
    };
    /**
     * OutdatedFact
     * @description A replaced or ended fact, the fact that closed it, and who still holds the old version (dramatic material for
     *     the director, RES-006 §6).
     */
    OutdatedFact: {
      closed_by: components["schemas"]["FactRecord"];
      fact: components["schemas"]["FactRecord"];
      /** Holders */
      holders: string[];
    };
    /**
     * PendingAct
     * @description TASK-004: an act the player put but has not done; nobody carries it out for them.
     */
    PendingAct: {
      /**
       * Act
       * @description The act, in a few words, as the player put it ('open the case', 'climb to the fourth floor')
       * @default
       */
      act: string;
      /**
       * Condition
       * @description With conditional: what it waits on ('if he lies'); else empty
       * @default
       */
      condition: string;
      /**
       * @description announced = they say they will do it; conditional = they will if something happens; proposed = they propose it to others ('shall we', 'let's'); asked = they ask leave for it ('may I'); offered = they offer it
       * @default announced
       */
      kind: components["schemas"]["PendingKind"];
    };
    /**
     * PendingKind
     * @description How the player put an act they have not done (``llm_schemas.PendingAct``, TASK-004).
     * @enum {string}
     */
    PendingKind: "announced" | "conditional" | "proposed" | "asked" | "offered";
    /**
     * PendingRecord
     * @description TASK-004: an open act of the player's, kept from the turn it was put (``GameWorld.pending_acts``).
     */
    PendingRecord: {
      /**
       * Act
       * @description The act, in a few words, as the player put it ('open the case', 'climb to the fourth floor')
       * @default
       */
      act: string;
      /**
       * Condition
       * @description With conditional: what it waits on ('if he lies'); else empty
       * @default
       */
      condition: string;
      /**
       * @description announced = they say they will do it; conditional = they will if something happens; proposed = they propose it to others ('shall we', 'let's'); asked = they ask leave for it ('may I'); offered = they offer it
       * @default announced
       */
      kind: components["schemas"]["PendingKind"];
      /**
       * Turn
       * @default 0
       */
      turn: number;
    };
    /**
     * PlaceLink
     * @description TASK-037: a way from a place to another, and how it stands.
     */
    PlaceLink: {
      /**
       * How
       * @default
       */
      how: string;
      /** @default open */
      state: components["schemas"]["LinkState"];
      /** To */
      to: string;
    };
    /**
     * PlannedEntry
     * @description TASK-120.1: how a person the player added, not in the story yet, comes into the new chapter.
     */
    PlannedEntry: {
      /**
       * Character Id
       * @description The waiting person's id, as WAITING TO COME IN lists it
       * @default
       */
      character_id: string;
      /**
       * Held
       * @description Only when they cannot come in this chapter: why, in a line (a person is held at one close at most). Else empty
       * @default
       */
      held: string;
      /**
       * Milestone Id
       * @description The id of the new arc's milestone the entry comes with or before. Empty when held
       * @default
       */
      milestone_id: string;
      /**
       * Way In
       * @description How they come in, in a line: an arrival, a message from them, a trace of what they have been doing, or someone tied to them bringing them up; light, and fitting where their record has them. Empty when held
       * @default
       */
      way_in: string;
      /**
       * Why Now
       * @description Why now, in a line. Empty when held
       * @default
       */
      why_now: string;
    };
    /**
     * PlayLayer
     * @description TASK-092: the play layer over the card's goals and secrets, which are never written after ingestion or
     *     promotion. Keyed by the item's id by its place in the record (``play_layer.goal_items``, ``secret_items``):
     *     'ruth_abara.G2', 'ruth_abara.S1'. Marked at each close (``story.marked_play_layer``); a mark is never taken back,
     *     and a secret's later close only adds who knows it. The arc planner, the director and the continuity check read
     *     it; the actor does not.
     */
    PlayLayer: {
      /**
       * Goals
       * @default {}
       */
      goals: {
        [key: string]: components["schemas"]["GoalMark"];
      };
      /**
       * Secrets
       * @default {}
       */
      secrets: {
        [key: string]: components["schemas"]["SecretMark"];
      };
    };
    /** PlayerDeleted */
    PlayerDeleted: {
      /** Deleted */
      deleted: string;
    };
    /** PlayerEntry */
    PlayerEntry: {
      /** Portrait */
      portrait: boolean;
      profile: components["schemas"]["PlayerProfile-Output"];
      /** Slug */
      slug: string;
      /** Updated */
      updated: number;
    };
    /** PlayerIntegration */
    "PlayerIntegration-Input": {
      /**
       * Adapted Background
       * @description The player's background translated into this setting's terms
       * @default
       */
      adapted_background: string;
      /**
       * Friction Points
       * @description Where the player profile clashes with the setting or card, and how it was reconciled
       */
      friction_points?: string[];
      /**
       * Hooks
       * @description Opportunities the world offers the player, phrased as situations - never as decisions the player makes
       */
      hooks?: string[];
      /**
       * In World Role
       * @description Who the player is in this setting
       * @default
       */
      in_world_role: string;
      /**
       * Npc Views
       * @description One entry per character
       */
      npc_views?: components["schemas"]["NPCView-Input"][];
      /**
       * Reason Present
       * @description Why the player is in the opening situation
       * @default
       */
      reason_present: string;
      /**
       * Undecided Player Intent
       * @description Things about the player's intentions that must stay undecided until the player acts
       */
      undecided_player_intent?: string[];
    };
    /** PlayerIntegration */
    "PlayerIntegration-Output": {
      /**
       * Adapted Background
       * @description The player's background translated into this setting's terms
       * @default
       */
      adapted_background: string;
      /**
       * Friction Points
       * @description Where the player profile clashes with the setting or card, and how it was reconciled
       */
      friction_points: string[];
      /**
       * Hooks
       * @description Opportunities the world offers the player, phrased as situations - never as decisions the player makes
       */
      hooks: string[];
      /**
       * In World Role
       * @description Who the player is in this setting
       * @default
       */
      in_world_role: string;
      /**
       * Npc Views
       * @description One entry per character
       */
      npc_views: components["schemas"]["NPCView-Output"][];
      /**
       * Reason Present
       * @description Why the player is in the opening situation
       * @default
       */
      reason_present: string;
      /**
       * Undecided Player Intent
       * @description Things about the player's intentions that must stay undecided until the player acts
       */
      undecided_player_intent: string[];
    };
    /** PlayerProfile */
    "PlayerProfile-Input": {
      /**
       * Appearance
       * @default
       */
      appearance: string;
      /**
       * Background
       * @default
       */
      background: string;
      /**
       * Content Boundaries
       * @default
       */
      content_boundaries: string;
      /**
       * Motivations
       * @default
       */
      motivations: string;
      /**
       * Name
       * @default Traveler
       */
      name: string;
      /**
       * Personality
       * @default
       */
      personality: string;
      /**
       * Pronouns
       * @default they/them
       */
      pronouns: string;
      /**
       * Tone Preferences
       * @default
       */
      tone_preferences: string;
    };
    /** PlayerProfile */
    "PlayerProfile-Output": {
      /**
       * Appearance
       * @default
       */
      appearance: string;
      /**
       * Background
       * @default
       */
      background: string;
      /**
       * Content Boundaries
       * @default
       */
      content_boundaries: string;
      /**
       * Motivations
       * @default
       */
      motivations: string;
      /**
       * Name
       * @default Traveler
       */
      name: string;
      /**
       * Personality
       * @default
       */
      personality: string;
      /**
       * Pronouns
       * @default they/them
       */
      pronouns: string;
      /**
       * Tone Preferences
       * @default
       */
      tone_preferences: string;
    };
    /** PlayerSaved */
    PlayerSaved: {
      /** Slug */
      slug: string;
    };
    /** PortraitSaved */
    PortraitSaved: {
      /** Slug */
      slug: string;
    };
    /**
     * PrepareRequest
     * @description TASK-104.1: get a card ready for a game of a saved player: ingestion's step 1 (the card alone) and step 2 (the
     *     player and the opening), each taken from its cache when it was run before.
     */
    PrepareRequest: {
      /** Card Id */
      card_id: string;
      /**
       * Force Refresh
       * @default false
       */
      force_refresh: boolean;
      /**
       * Greeting
       * @default 0
       */
      greeting: number;
      /** Player */
      player: string;
    };
    /**
     * PreparedEdit
     * @description TASK-117.2: the editable parts of a card prepared for a player and an opening.
     */
    PreparedEdit: {
      arc: components["schemas"]["DirectorArc-Input"];
      /** Events */
      events?: components["schemas"]["SeedEvent-Input"][];
      player_integration: components["schemas"]["PlayerIntegration-Input"];
      scene: components["schemas"]["SceneSnapshot-Input"];
      /** Threads */
      threads?: components["schemas"]["Thread-Input"][];
    };
    /**
     * PreparedEntry
     * @description TASK-104.1: a card prepared for a player and an opening (ingestion's step 2, cached).
     */
    PreparedEntry: {
      /** Card Id */
      card_id: string;
      /** Edited */
      edited: boolean;
      /** Greeting */
      greeting: number;
      /** Ok */
      ok: boolean;
      /** Player Key */
      player_key: string;
      /** Player Name */
      player_name: string;
      /** Updated */
      updated: number;
    };
    /**
     * Pressure
     * @enum {string}
     */
    Pressure: "low" | "medium" | "high";
    /**
     * PromoteStep
     * @description 0.4.1: a person introduced in play made an actor (or not, ``error``): on their own after enough turns, or at
     *     the player's request (``manual``, with an optional canon ``brief``).
     */
    PromoteStep: {
      /**
       * Added
       * @default false
       */
      added: boolean;
      /**
       * Backstory
       * @default []
       */
      backstory: string[];
      /**
       * Brief
       * @default
       */
      brief: string;
      character: components["schemas"]["CharacterRecord-Output"] | null;
      /**
       * Checked
       * @default []
       */
      checked: string[];
      /**
       * Error
       * @default
       */
      error: string;
      /**
       * Events
       * @default []
       */
      events: string[];
      /**
       * @description discriminator enum property added by openapi-typescript
       * @enum {string}
       */
      kind: "promote";
      /**
       * Manual
       * @default false
       */
      manual: boolean;
      /**
       * Mentions
       * @default []
       */
      mentions: string[];
      /**
       * Seen Turns
       * @default []
       */
      seen_turns: number[];
    };
    /** ProposedEvent */
    ProposedEvent: {
      /**
       * Description
       * @default
       */
      description: string;
      /** @default ok */
      feasibility: components["schemas"]["Feasibility"];
      /**
       * Reason
       * @description Why it is questionable/impossible given the scene and world rules (empty if ok)
       * @default
       */
      reason: string;
    };
    /**
     * ProseLength
     * @enum {string}
     */
    ProseLength: "short" | "medium" | "long";
    /**
     * Purpose
     * @description What a passage of prose is for.
     * @enum {string}
     */
    Purpose: "turn" | "opening" | "chapter" | "epilogue";
    /**
     * RawCard
     * @description TASK-104.3: a card's JSON as SillyTavern stores it, in the V2 shape; every field it has is kept, those the
     *     engine does not read included (``data.extensions``, a V3 card's own fields).
     */
    RawCard: {
      /** Data */
      data: {
        [key: string]: unknown;
      };
      /**
       * Spec
       * @default chara_card_v2
       */
      spec: string;
      /**
       * Spec Version
       * @default 2.0
       */
      spec_version: string;
    } & {
      [key: string]: unknown;
    };
    /**
     * RawStep
     * @description A record that fits no model (a save older than its reader expects): shown as JSON.
     */
    RawStep: {
      /**
       * Data
       * @default {}
       */
      data: {
        [key: string]: unknown;
      };
      /**
       * @description discriminator enum property added by openapi-typescript
       * @enum {string}
       */
      kind: "raw";
    };
    /** Readout */
    Readout: {
      /**
       * Appointments
       * @default []
       */
      appointments: components["schemas"]["AppointmentReadout"][];
      /**
       * Briefing
       * @default []
       */
      briefing: components["schemas"]["Briefing"][];
      calendar: components["schemas"]["CalendarReadout"] | null;
      clock: components["schemas"]["ClockReadout"] | null;
      /**
       * Gauges
       * @default []
       */
      gauges: components["schemas"]["GaugeReadout"][];
    };
    /**
     * RefusedFact
     * @description TASK-056: a fact of the chronicler's answer that code refused after the retry, kept with the reason (never shown
     *     to a role).
     */
    RefusedFact: {
      /**
       * Raw
       * @default {}
       */
      raw: {
        [key: string]: unknown;
      };
      /**
       * Reason
       * @default
       */
      reason: string;
      /** Turn */
      turn: number;
      /** Unit */
      unit: string;
    };
    /** Rejection */
    Rejection: {
      /**
       * Proposal
       * @default
       */
      proposal: string;
      /**
       * Reason
       * @default
       */
      reason: string;
      /**
       * Source
       * @description 'player' or a character id
       * @default
       */
      source: string;
    };
    /** Relationship */
    "Relationship-Input": {
      /**
       * Notes
       * @default
       */
      notes: string;
      /**
       * Stance
       * @description How this character feels about them
       * @default
       */
      stance: string;
      /**
       * Target
       * @description Name of the other character (not {{user}})
       * @default
       */
      target: string;
    };
    /** Relationship */
    "Relationship-Output": {
      /**
       * Notes
       * @default
       */
      notes: string;
      /**
       * Stance
       * @description How this character feels about them
       * @default
       */
      stance: string;
      /**
       * Target
       * @description Name of the other character (not {{user}})
       * @default
       */
      target: string;
    };
    /** RerollAccepted */
    RerollAccepted: {
      /**
       * Accepted
       * @default true
       * @constant
       */
      accepted: true;
      /** Variant */
      variant: number;
    };
    /** Reveal */
    Reveal: {
      /**
       * Fact
       * @default
       */
      fact: string;
      /**
       * Recipient Ids
       * @default []
       */
      recipient_ids: string[];
    };
    /**
     * ReviewMode
     * @description When a continuity review may ask for a rewrite, in the order the reviews run.
     * @enum {string}
     */
    ReviewMode: "any" | "editor" | "none";
    /**
     * RoleRow
     * @description One stage's table, ``[planner.roles.<stage>]``: each of ``SettingsForm.role_fields`` (None: not set).
     */
    RoleRow: {
      /**
       * Hint
       * @default
       */
      hint: string;
      /** Stage */
      stage: string;
      /**
       * Values
       * @default {}
       */
      values: {
        [key: string]: unknown;
      };
    };
    /**
     * RoleStatus
     * @description Result of an online check (``LLMClient.check_status``).
     */
    RoleStatus: {
      /** Message */
      message: string;
      status: components["schemas"]["OnlineStatus"];
    };
    /** RolesStatus */
    RolesStatus: {
      planner: components["schemas"]["RoleStatus"];
      writer: components["schemas"]["RoleStatus"];
    };
    /** RunDetail */
    RunDetail: {
      player: components["schemas"]["PlayerProfile-Output"];
      /** Run Id */
      run_id: string;
      /** States */
      states: components["schemas"]["SessionState"][];
    };
    /** RunSummary */
    RunSummary: {
      /** Cards */
      cards: number;
      player: components["schemas"]["PlayerProfile-Output"];
      /** Player Name */
      player_name: string;
      /** Run Id */
      run_id: string;
    };
    /** SameAs */
    SameAs: {
      /**
       * Id
       * @description The id of a place or thing that turned out to be one already listed (e.g. 'p7')
       * @default
       */
      id: string;
      /**
       * Same As
       * @description The listed id it is (e.g. 'p2')
       * @default
       */
      same_as: string;
    };
    /**
     * SceneClock
     * @description TASK-042: the scene's time as engine state. Its minutes count from midnight of the day the game opened on;
     *     the time now is the opening's minute plus every step (``scene_clock.now``), so undo, swipes and forks, which
     *     restore the state, cut it at their turn. It never goes back. ``scene.time`` is rendered from it.
     */
    SceneClock: {
      /**
       * Appointments
       * @default []
       */
      appointments: components["schemas"]["Appointment"][];
      /**
       * Approximate
       * @default false
       */
      approximate: boolean;
      /**
       * Era
       * @default
       */
      era: string;
      /**
       * First Day
       * @default 0
       */
      first_day: number;
      /**
       * Opening
       * @default
       */
      opening: string;
      /**
       * Precision
       * @default part
       */
      precision: string;
      /**
       * Scene Start
       * @default 0
       */
      scene_start: number;
      /**
       * Shown
       * @default
       */
      shown: string;
      /**
       * Start
       * @default 0
       */
      start: number;
      /**
       * Steps
       * @default []
       */
      steps: components["schemas"]["ClockStep"][];
      /**
       * Style
       * @default
       */
      style: string;
      /**
       * Weekday
       * @default -1
       */
      weekday: number;
    };
    /** SceneSnapshot */
    "SceneSnapshot-Input": {
      /**
       * Active Thread Ids
       * @description thread ids live in this scene
       */
      active_thread_ids?: string[];
      /**
       * Atmosphere
       * @default
       */
      atmosphere: string;
      /**
       * Location
       * @default
       */
      location: string;
      /**
       * Notable Objects
       * @description Objects that matter or could matter
       */
      notable_objects?: string[];
      /**
       * Place Id
       * @default
       */
      place_id: string;
      /**
       * Present Character Ids
       * @description character ids present at the opening (may include 'player')
       */
      present_character_ids?: string[];
      /**
       * Scene Goal
       * @description What the opening scene is trying to establish dramatically (not what the player does)
       * @default
       */
      scene_goal: string;
      /**
       * Time
       * @default
       */
      time: string;
    };
    /** SceneSnapshot */
    "SceneSnapshot-Output": {
      /**
       * Active Thread Ids
       * @description thread ids live in this scene
       */
      active_thread_ids: string[];
      /**
       * Atmosphere
       * @default
       */
      atmosphere: string;
      /**
       * Location
       * @default
       */
      location: string;
      /**
       * Notable Objects
       * @description Objects that matter or could matter
       */
      notable_objects: string[];
      /**
       * Place Id
       * @default
       */
      place_id: string;
      /**
       * Present Character Ids
       * @description character ids present at the opening (may include 'player')
       */
      present_character_ids: string[];
      /**
       * Scene Goal
       * @description What the opening scene is trying to establish dramatically (not what the player does)
       * @default
       */
      scene_goal: string;
      /**
       * Time
       * @default
       */
      time: string;
    };
    /** SceneUpdate */
    SceneUpdate: {
      /**
       * Add Present Ids
       * @default []
       */
      add_present_ids: string[];
      /**
       * Atmosphere
       * @description new atmosphere (the weather, the light, the mood of the place), only if it changed; never the time
       * @default
       */
      atmosphere: string;
      /**
       * @description How much in-world time this beat takes, from what is played in it (the engine keeps the clock and the time shown): moments = a few lines, a look; minutes = a short exchange, a small task; a_while = a long talk, a search, a meal, a walk across town (about twenty minutes); an_hour; hours = about three hours, only when the player waits, rests, sleeps or skips ahead, or makes a long journey; until = the player waits, rests or sleeps until a time (give it in until): a beat that goes on the next morning or a later day (the player sleeps the night, the story moves to the next day) is always until, never hours
       * @default moments
       */
      elapsed: components["schemas"]["Elapsed"];
      /**
       * Inside
       * @description Only with a new location: the id of the listed place it is part of, if it is one (a room in a listed house, a galley on a listed deck). Else empty
       * @default
       */
      inside: string;
      /**
       * Location
       * @description Only if the player is now in a place that is not listed: its short name, a few words that name it and nothing else (e.g. 'the Standing Stone, common room'). Never a new description of the place they are in: how it looks now goes in atmosphere
       * @default
       */
      location: string;
      /**
       * Objects
       * @description Only if the notable objects in this place changed: the complete new list of what is here now, each with its state. Keep the id in front of a thing already listed, in its new state ('[i4] the planner, closed'); a new thing has none ('a half-empty bottle on the bar'). Objects only, not people. Leave out what left with someone or was used up. Empty = unchanged.
       */
      objects: string[];
      /**
       * On Line
       * @description Only for someone who goes elsewhere in this beat and stays on the line (a call, the comm), or who is heard through one without being here: who, and how they are heard. Empty = unchanged.
       */
      on_line: components["schemas"]["OnLine"][];
      /**
       * Place Id
       * @description Only if the player is now in another place: its id, if it is one of the listed PLACES (also when they are back in it). Empty if they have not moved, or if the place is new (then location)
       * @default
       */
      place_id: string;
      /**
       * Player Gains
       * @description Things the player now carries on them (took, was given, bought; id empty), or a carried item that changed (its state, a lasting property or visibility; with its id, replaces that item)
       */
      player_gains: components["schemas"]["CarriedItem"][];
      /**
       * Player Loses
       * @description Ids of carried items (e.g. 'i2') the player no longer carries (gave away, dropped, used up)
       */
      player_loses: string[];
      /**
       * Remove Present Ids
       * @default []
       */
      remove_present_ids: string[];
      /**
       * Time Changes
       * @description Only what time or the player's action did to a thing the player carries that the beat's own events do not: on a beat of an_hour or more, what that time did to it; on any beat, a thing they hold that their stated action cannot be done holding (a full cup, a plate, a lit candle). Each by its id, with a reason. Empty = nothing changed.
       */
      time_changes: components["schemas"]["TimeChange"][];
      /**
       * Until
       * @description Only with elapsed until: the time the player waits for, or the time the beat goes on at, as said in the story ('dawn', 'the next morning', '8 a.m. the next morning', '6 p.m.', 'when the bell rings at nine'); else empty
       * @default
       */
      until: string;
      /**
       * Ways
       * @description Only if a way from this place to another changed or was found this beat (a hatch locked or forced, a passage found). Empty = unchanged.
       */
      ways: components["schemas"]["WayUpdate"][];
    };
    /** ScheduleScore */
    ScheduleScore: {
      /** Id */
      id: string;
      /** Name */
      name: string;
      /** Parts */
      parts: {
        [key: string]: number;
      };
      /** Score */
      score: number;
    };
    /** SchedulerStep */
    SchedulerStep: {
      /**
       * @description discriminator enum property added by openapi-typescript
       * @enum {string}
       */
      kind: "scheduler";
      /**
       * Max Actors
       * @default 0
       */
      max_actors: number;
      /**
       * Picked
       * @default []
       */
      picked: string[];
      /**
       * Scores
       * @default []
       */
      scores: components["schemas"]["ScheduleScore"][];
      /**
       * Threshold
       * @default 0
       */
      threshold: number;
    };
    /**
     * SecretMark
     * @description TASK-092: a card secret the story has let out: who knows it now (a character id, ``PLAYER_ID`` for the player,
     *     or the story's own words for a group the cast has no id for) and from which turn. The keeper is never listed.
     */
    SecretMark: {
      /**
       * Known By
       * @default {}
       */
      known_by: {
        [key: string]: number;
      };
    };
    /** Section */
    Section: {
      /** Fields */
      fields: components["schemas"]["Field"][];
      /** Hint */
      hint: string;
      /** Name */
      name: string;
    };
    /** SeedEvent */
    "SeedEvent-Input": {
      /**
       * Actor Ids
       * @default []
       */
      actor_ids: string[];
      /**
       * Description
       * @default
       */
      description: string;
      /**
       * Id
       * @default
       */
      id: string;
      /** @default card */
      provenance: components["schemas"]["EventOrigin"];
      /**
       * When
       * @description 'backstory', 'opening', or a relative time
       * @default
       */
      when: string;
      /**
       * Where
       * @default
       */
      where: string;
      /**
       * Witness Ids
       * @description characters who know about this event first-hand
       */
      witness_ids?: string[];
    };
    /** SeedEvent */
    "SeedEvent-Output": {
      /**
       * Actor Ids
       * @default []
       */
      actor_ids: string[];
      /**
       * Description
       * @default
       */
      description: string;
      /**
       * Id
       * @default
       */
      id: string;
      /** @default card */
      provenance: components["schemas"]["EventOrigin"];
      /**
       * When
       * @description 'backstory', 'opening', or a relative time
       * @default
       */
      when: string;
      /**
       * Where
       * @default
       */
      where: string;
      /**
       * Witness Ids
       * @description characters who know about this event first-hand
       */
      witness_ids: string[];
    };
    /** SeedStep */
    SeedStep: {
      /**
       * Events
       * @default []
       */
      events: components["schemas"]["EventRecord"][];
      /**
       * @description discriminator enum property added by openapi-typescript
       * @enum {string}
       */
      kind: "seed";
      /**
       * Knowledge
       * @default {}
       */
      knowledge: {
        [key: string]: string[];
      };
      models: components["schemas"]["ModelsInfo"] | null;
      /**
       * Npc State
       * @default {}
       */
      npc_state: {
        [key: string]: components["schemas"]["NPCRuntime"];
      };
      scene: components["schemas"]["SceneSnapshot-Output"];
    };
    /** SessionState */
    SessionState: {
      analysis: components["schemas"]["CardAnalysis-Output"] | null;
      arc: components["schemas"]["DirectorArc-Output"] | null;
      /** Card Id */
      card_id: string;
      /** Card Name */
      card_name: string;
      /**
       * Characters
       * @default []
       */
      characters: components["schemas"]["CharacterRecord-Output"][];
      /** Error */
      error: string | null;
      /**
       * Events
       * @default []
       */
      events: components["schemas"]["SeedEvent-Output"][];
      /**
       * Greeting
       * @default 0
       */
      greeting: number;
      player: components["schemas"]["PlayerProfile-Output"];
      player_integration: components["schemas"]["PlayerIntegration-Output"] | null;
      /**
       * Run Id
       * @default
       */
      run_id: string;
      scene: components["schemas"]["SceneSnapshot-Output"] | null;
      /** Source File */
      source_file: string;
      /** Stages */
      stages: {
        [key: string]: components["schemas"]["StageStatus"];
      };
      /**
       * Threads
       * @default []
       */
      threads: components["schemas"]["Thread-Output"][];
      /**
       * Trace
       * @default []
       */
      trace: components["schemas"]["LLMCall"][];
      /**
       * Validation Warnings
       * @default []
       */
      validation_warnings: string[];
    };
    /** Setting */
    "Setting-Input": {
      /**
       * Era
       * @description Era / technology level / time period
       * @default
       */
      era: string;
      /**
       * Genre
       * @description Genre(s)
       * @default
       */
      genre: string;
      /**
       * Name
       * @description Name of the world/setting, e.g. 'Night City' or 'Forgotten Realms - Amn'
       * @default
       */
      name: string;
      /**
       * Summary
       * @description 3-5 sentence summary of the world as it matters to this story
       * @default
       */
      summary: string;
      /**
       * Tone
       * @description Dominant tone of the fiction
       * @default
       */
      tone: string;
      /**
       * World Rules
       * @description Hard constraints of the world (magic, tech, politics, physics) that the story must respect
       */
      world_rules?: string[];
    };
    /** Setting */
    "Setting-Output": {
      /**
       * Era
       * @description Era / technology level / time period
       * @default
       */
      era: string;
      /**
       * Genre
       * @description Genre(s)
       * @default
       */
      genre: string;
      /**
       * Name
       * @description Name of the world/setting, e.g. 'Night City' or 'Forgotten Realms - Amn'
       * @default
       */
      name: string;
      /**
       * Summary
       * @description 3-5 sentence summary of the world as it matters to this story
       * @default
       */
      summary: string;
      /**
       * Tone
       * @description Dominant tone of the fiction
       * @default
       */
      tone: string;
      /**
       * World Rules
       * @description Hard constraints of the world (magic, tech, politics, physics) that the story must respect
       */
      world_rules: string[];
    };
    /** SettingsForm */
    SettingsForm: {
      /**
       * Models
       * @default []
       */
      models: components["schemas"]["Endpoint"][];
      /**
       * Path
       * @default
       */
      path: string;
      planner: components["schemas"]["Endpoint"];
      /**
       * Problem
       * @default
       */
      problem: string;
      /**
       * Role Fields
       * @default []
       */
      role_fields: components["schemas"]["Field"][];
      /**
       * Sections
       * @default []
       */
      sections: components["schemas"]["Section"][];
      /**
       * Stages
       * @default []
       */
      stages: components["schemas"]["StageInfo"][];
      writer: components["schemas"]["Endpoint"];
    };
    /** StageInfo */
    StageInfo: {
      /** Hint */
      hint: string;
      /**
       * Role
       * @enum {string}
       */
      role: "planner" | "writer";
      /** Stage */
      stage: string;
    };
    /** StageStatus */
    StageStatus: {
      /**
       * Detail
       * @default
       */
      detail: string;
      /** Seconds */
      seconds: number | null;
      /** @default pending */
      status: components["schemas"]["IngestStatus"];
    };
    /**
     * StepEdits
     * @description TASK-117.1: a card's step 1 as edited on the card screen.
     */
    StepEdits: {
      /** Edited At */
      edited_at: number;
      /** Problem */
      problem: string;
      /** Prompt Version */
      prompt_version: string;
    };
    /**
     * StepRecord
     * @description TASK-066: a step's whole record, read from the game's trace file (``GET .../entries/{id}/data``).
     */
    StepRecord: {
      /** Data */
      data:
        | components["schemas"]["SeedStep"]
        | components["schemas"]["NarrationStep"]
        | components["schemas"]["ArcPlannerStep"]
        | components["schemas"]["OutcomeStep"]
        | components["schemas"]["TimeAwayStep"]
        | components["schemas"]["InterpreterStep"]
        | components["schemas"]["DirectorStep"]
        | components["schemas"]["SchedulerStep"]
        | components["schemas"]["ActorStep"]
        | components["schemas"]["AdjudicatorStep"]
        | components["schemas"]["CommitStep"]
        | components["schemas"]["WriterStep"]
        | components["schemas"]["ContinuityStep"]
        | components["schemas"]["ValidateStep"]
        | components["schemas"]["PromoteStep"]
        | components["schemas"]["AsksStep"]
        | components["schemas"]["ConsolidateStep"]
        | components["schemas"]["ChronicleStep"]
        | components["schemas"]["ChatStep"]
        | components["schemas"]["EditStep"]
        | components["schemas"]["KeeperStep"]
        | components["schemas"]["BookStep"]
        | components["schemas"]["EmptyStep"]
        | components["schemas"]["RawStep"];
    };
    /**
     * StepStatus
     * @enum {string}
     */
    StepStatus: "running" | "done" | "skipped" | "error";
    /**
     * StepView
     * @description A pipeline step's row: its typed record (``data.kind`` tells which) and how many LLM calls it made.
     *
     *     The calls themselves (prompts included, the bulk of a game) come from ``GET .../entries/{id}/calls``. TASK-066:
     *     a step read from a save keeps only part of its record, so ``data`` is None and the record comes from
     *     ``GET .../entries/{id}/data``.
     */
    StepView: {
      /** Call Count */
      call_count: number;
      /** Data */
      data:
        | (
            | components["schemas"]["SeedStep"]
            | components["schemas"]["NarrationStep"]
            | components["schemas"]["ArcPlannerStep"]
            | components["schemas"]["OutcomeStep"]
            | components["schemas"]["TimeAwayStep"]
            | components["schemas"]["InterpreterStep"]
            | components["schemas"]["DirectorStep"]
            | components["schemas"]["SchedulerStep"]
            | components["schemas"]["ActorStep"]
            | components["schemas"]["AdjudicatorStep"]
            | components["schemas"]["CommitStep"]
            | components["schemas"]["WriterStep"]
            | components["schemas"]["ContinuityStep"]
            | components["schemas"]["ValidateStep"]
            | components["schemas"]["PromoteStep"]
            | components["schemas"]["AsksStep"]
            | components["schemas"]["ConsolidateStep"]
            | components["schemas"]["ChronicleStep"]
            | components["schemas"]["ChatStep"]
            | components["schemas"]["EditStep"]
            | components["schemas"]["KeeperStep"]
            | components["schemas"]["BookStep"]
            | components["schemas"]["EmptyStep"]
            | components["schemas"]["RawStep"]
          )
        | null;
      /** Name */
      name: string;
      /** Seconds */
      seconds: number | null;
      status: components["schemas"]["StepStatus"];
      /** Summary */
      summary: string;
      /** Title */
      title: string;
    };
    /**
     * StoryDirection
     * @description TASK-091: the direction above the chapters, revised at each close: what the whole story is about, how it could
     *     end and the next chapter's job. A guide for the planners, never a schedule. TASK-096: no line a chapter (copied
     *     from close to close, it carried its errors on), and the model lists only the ended chapter's choices: the engine
     *     keeps the earlier ones as written (``GameWorld.kept_choices``).
     */
    StoryDirection: {
      /**
       * Central Question
       * @description The one question the whole story turns on (not a chapter's)
       * @default
       */
      central_question: string;
      /**
       * Chapter Line
       * @description One sentence: what the ended chapter did for the story
       * @default
       */
      chapter_line: string;
      /**
       * Choices Made
       * @description The choices the player character made in the ended chapter only, at most 6, the weightiest first: one short line each
       */
      choices_made: string[];
      /**
       * Next Chapter
       * @description The next chapter's job in the story, in one or two sentences: what it should move or test
       * @default
       */
      next_chapter: string;
      /**
       * Possible Endings
       * @description 2 or 3 ways the whole story could end, one sentence each: what the ending turns on and how it could go
       */
      possible_endings: string[];
      /**
       * Premise
       * @description The story's premise as play has made it, in one or two sentences
       * @default
       */
      premise: string;
    };
    /**
     * StruckEvent
     * @description TASK-060: an accepted event the player was there for that the prose does not show in full (the continuity review
     *     named it). With ``shown`` the ledger's event was corrected to that text; without, it was struck from the ledger and
     *     every character's knowledge. ``event`` is the event as the adjudicator wrote it, kept for the record; no role is
     *     shown it.
     */
    StruckEvent: {
      event: components["schemas"]["EventRecord"];
      /** @default adds */
      kind: components["schemas"]["UnshownKind"];
      /**
       * Knowers
       * @default []
       */
      knowers: string[];
      /**
       * Quote
       * @default
       */
      quote: string;
      /**
       * Shown
       * @default
       */
      shown: string;
    };
    /** Surprise */
    "Surprise-Input": {
      /**
       * Affected Thread Id
       * @description thread id this alters
       * @default
       */
      affected_thread_id: string;
      /**
       * Cause Foreshadowing
       * @description Existing fact/motive that makes it plausible, and how to foreshadow it
       * @default
       */
      cause_foreshadowing: string;
      /**
       * Cost
       * @description What it costs someone
       * @default
       */
      cost: string;
      /**
       * Description
       * @default
       */
      description: string;
      /**
       * Id
       * @description short id, e.g. 's1'
       * @default
       */
      id: string;
      /**
       * Npc Motive
       * @description Which NPC drives it and why
       * @default
       */
      npc_motive: string;
      /**
       * Observable Consequence
       * @description What visibly changes in the world
       * @default
       */
      observable_consequence: string;
      /**
       * Player Choice Offered
       * @description The meaningful choice it opens for the player
       * @default
       */
      player_choice_offered: string;
      /**
       * Title
       * @default
       */
      title: string;
    };
    /** Surprise */
    "Surprise-Output": {
      /**
       * Affected Thread Id
       * @description thread id this alters
       * @default
       */
      affected_thread_id: string;
      /**
       * Cause Foreshadowing
       * @description Existing fact/motive that makes it plausible, and how to foreshadow it
       * @default
       */
      cause_foreshadowing: string;
      /**
       * Cost
       * @description What it costs someone
       * @default
       */
      cost: string;
      /**
       * Description
       * @default
       */
      description: string;
      /**
       * Id
       * @description short id, e.g. 's1'
       * @default
       */
      id: string;
      /**
       * Npc Motive
       * @description Which NPC drives it and why
       * @default
       */
      npc_motive: string;
      /**
       * Observable Consequence
       * @description What visibly changes in the world
       * @default
       */
      observable_consequence: string;
      /**
       * Player Choice Offered
       * @description The meaningful choice it opens for the player
       * @default
       */
      player_choice_offered: string;
      /**
       * Title
       * @default
       */
      title: string;
    };
    /** SwipeRequest */
    SwipeRequest: {
      /** Index */
      index: number;
    };
    /** SwipeResult */
    SwipeResult: {
      /** Count */
      count: number;
      /** Index */
      index: number;
    };
    /** Thread */
    "Thread-Input": {
      /**
       * Description
       * @default
       */
      description: string;
      /**
       * Id
       * @description short id, e.g. 't1'
       * @default
       */
      id: string;
      /**
       * Involved Character Ids
       * @description character ids, or 'player'
       */
      involved_character_ids?: string[];
      /**
       * Stakes
       * @description What is at risk / what changes depending on how it resolves
       * @default
       */
      stakes: string;
      /**
       * Title
       * @default
       */
      title: string;
    };
    /** Thread */
    "Thread-Output": {
      /**
       * Description
       * @default
       */
      description: string;
      /**
       * Id
       * @description short id, e.g. 't1'
       * @default
       */
      id: string;
      /**
       * Involved Character Ids
       * @description character ids, or 'player'
       */
      involved_character_ids: string[];
      /**
       * Stakes
       * @description What is at risk / what changes depending on how it resolves
       * @default
       */
      stakes: string;
      /**
       * Title
       * @default
       */
      title: string;
    };
    /**
     * ThreadStatus
     * @enum {string}
     */
    ThreadStatus: "open" | "advanced" | "resolved" | "dropped";
    /** ThreadUpdate */
    ThreadUpdate: {
      /**
       * Note
       * @default
       */
      note: string;
      /** @default advanced */
      status: components["schemas"]["ThreadStatus"];
      /**
       * Thread Id
       * @default
       */
      thread_id: string;
    };
    /**
     * TimeAwayStep
     * @description TASK-040.2: what the time away did to the things of the place the scene came back to, before the prose.
     */
    TimeAwayStep: {
      /**
       * Away Minutes
       * @default 0
       */
      away_minutes: number;
      /**
       * Changes
       * @default []
       */
      changes: string[];
      /**
       * @description discriminator enum property added by openapi-typescript
       * @enum {string}
       */
      kind: "time_away";
      /**
       * Place
       * @default
       */
      place: string;
    };
    /**
     * TimeChange
     * @description TASK-040: what time or the player's action did to one thing, by its id, with a reason.
     */
    TimeChange: {
      /**
       * Id
       * @description The thing's id as listed (e.g. 'i4'): a thing here or a thing the player carries
       * @default
       */
      id: string;
      /**
       * Now
       * @description The thing as it is now: its name with how it is now ('the apple, bruised and soft', 'an empty paper cup', 'a lantern, burned out'); words such as lit, hot, full, fresh say how it is, so say how it is now. Empty if it is gone (eaten, drunk, burned away, taken, dropped)
       * @default
       */
      now: string;
      /**
       * Reason
       * @description Why, in a few words: what the time, the place or the player's action did to it ('fifteen hours on a warm counter', 'dropped to climb out of the window')
       * @default
       */
      reason: string;
      /**
       * To
       * @description Only if it was taken somewhere listed under PLACES (a lost property office, a guard's room): that place's id; else empty
       * @default
       */
      to: string;
    };
    /**
     * TimeSet
     * @description TASK-042.4: a time set in the story, held on the engine's clock (``state.Appointment``).
     */
    TimeSet: {
      /**
       * At
       * @description When, exactly as the story sets it: a time ('6:20 a.m. Friday', 'two o'clock', 'dawn') or a time from now ('in twenty minutes', 'nine minutes left')
       * @default
       */
      at: string;
      /**
       * What
       * @description What is set for then, a few words ('Claire lands', 'the fan-sign begins', 'the air runs out')
       * @default
       */
      what: string;
    };
    /** TurnAccepted */
    TurnAccepted: {
      /**
       * Accepted
       * @default true
       * @constant
       */
      accepted: true;
      /** Turn */
      turn: number;
    };
    /** TurnRequest */
    TurnRequest: {
      /** Text */
      text: string;
    };
    /** UndoResult */
    UndoResult: {
      /** Turn */
      turn: number;
    };
    /**
     * UnshownEvent
     * @description TASK-060: an accepted event of this beat that the prose does not show in full. The engine replaces its text with
     *     ``shown``, or strikes it when nothing of it is shown.
     */
    UnshownEvent: {
      /**
       * Id
       * @description The event's id as listed under ACCEPTED EVENTS THIS BEAT (e.g. 'T12.3')
       * @default
       */
      id: string;
      /**
       * @description absent = nothing of it is in the prose; adds = it states something of substance the prose does not show; contradicts = the prose shows something incompatible with it
       * @default adds
       */
      kind: components["schemas"]["UnshownKind"];
      /**
       * Quote
       * @description The event's words that are not shown, as short as identifies them
       * @default
       */
      quote: string;
      /**
       * Shown
       * @description The event rewritten to state only what the prose shows of it: its own words, with the unshown part left out (for contradicts, also the part the prose contradicts). Empty when nothing of the event is shown
       * @default
       */
      shown: string;
    };
    /**
     * UnshownKind
     * @description TASK-060: how an accepted event the player was there for fails to be in the prose.
     * @enum {string}
     */
    UnshownKind: "absent" | "adds" | "contradicts";
    /**
     * UsageRow
     * @description The totals of a set of calls: one stage, one model, or the whole game.
     */
    UsageRow: {
      /**
       * Cached Tokens
       * @default 0
       */
      cached_tokens: number;
      /**
       * Calls
       * @default 0
       */
      calls: number;
      /**
       * Completion Tokens
       * @default 0
       */
      completion_tokens: number;
      /**
       * Failed
       * @default 0
       */
      failed: number;
      /** Key */
      key: string;
      /**
       * Latency S
       * @default 0
       */
      latency_s: number;
      /**
       * Models
       * @default []
       */
      models: string[];
      /**
       * Prompt Tokens
       * @default 0
       */
      prompt_tokens: number;
      /**
       * Reasoning Estimated
       * @default 0
       */
      reasoning_estimated: number;
      /**
       * Reasoning Tokens
       * @default 0
       */
      reasoning_tokens: number;
      /**
       * Unreported
       * @default 0
       */
      unreported: number;
    };
    /** ValidateStep */
    ValidateStep: {
      /**
       * @description discriminator enum property added by openapi-typescript
       * @enum {string}
       */
      kind: "validate";
      /**
       * Warnings
       * @default []
       */
      warnings: string[];
    };
    /** ValidationError */
    ValidationError: {
      /** Context */
      ctx?: Record<string, never>;
      /** Input */
      input?: unknown;
      /** Location */
      loc: (string | number)[];
      /** Message */
      msg: string;
      /** Error Type */
      type: string;
    };
    /**
     * Verdict
     * @enum {string}
     */
    Verdict: "ok" | "minor" | "rewrite";
    /** Voice */
    "Voice-Input": {
      /**
       * Sample Lines
       * @description 2-3 short lines of dialogue in this character's voice, preferably quoted from the card's examples
       */
      sample_lines?: string[];
      /**
       * Speech Patterns
       * @description Distinctive speech habits, verbal tics, register
       */
      speech_patterns?: string[];
      /**
       * Vocabulary
       * @description Word choice / dialect / jargon notes
       * @default
       */
      vocabulary: string;
    };
    /** Voice */
    "Voice-Output": {
      /**
       * Sample Lines
       * @description 2-3 short lines of dialogue in this character's voice, preferably quoted from the card's examples
       */
      sample_lines: string[];
      /**
       * Speech Patterns
       * @description Distinctive speech habits, verbal tics, register
       */
      speech_patterns: string[];
      /**
       * Vocabulary
       * @description Word choice / dialect / jargon notes
       * @default
       */
      vocabulary: string;
    };
    /**
     * WayUpdate
     * @description TASK-037.5: a way from the scene's place that changed or was found.
     */
    WayUpdate: {
      /**
       * How
       * @description What the way is, a few words ('the inner hatch', 'the back stairs'); else empty
       * @default
       */
      how: string;
      /**
       * @description open = passable; blocked = locked, sealed or jammed; hidden = only the planners know of it
       * @default open
       */
      state: components["schemas"]["LinkState"];
      /**
       * To
       * @description The listed place it leads to (its id, e.g. 'p7')
       * @default
       */
      to: string;
    };
    /** WriterStep */
    WriterStep: {
      beat_sheet: components["schemas"]["BeatSheet"];
      /**
       * Correction
       * @default
       */
      correction: string;
      /**
       * @description discriminator enum property added by openapi-typescript
       * @enum {string}
       */
      kind: "writer";
      /**
       * Model
       * @default
       */
      model: string;
      /**
       * Purpose
       * @default
       */
      purpose: components["schemas"]["Purpose"] | "";
      /**
       * Retry Reason
       * @default
       */
      retry_reason: string;
      /**
       * Warnings
       * @default []
       */
      warnings: string[];
    };
  };
  responses: never;
  parameters: never;
  requestBodies: never;
  headers: never;
  pathItems: never;
}
export type $defs = Record<string, never>;
export interface operations {
  list_cards: {
    parameters: {
      query?: never;
      header?: never;
      path?: never;
      cookie?: never;
    };
    requestBody?: never;
    responses: {
      /** @description Successful Response */
      200: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["CardList"];
        };
      };
      /** @description Not Found */
      404: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
    };
  };
  create_card: {
    parameters: {
      query?: never;
      header?: never;
      path?: never;
      cookie?: never;
    };
    requestBody: {
      content: {
        "application/json": components["schemas"]["RawCard"];
      };
    };
    responses: {
      /** @description Successful Response */
      200: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["CardSaved"];
        };
      };
      /** @description Not a card the engine can load */
      400: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Not Found */
      404: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Validation Error */
      422: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  import_card: {
    parameters: {
      query?: {
        name?: string;
      };
      header?: never;
      path?: never;
      cookie?: never;
    };
    requestBody: {
      content: {
        "application/json": string;
        "application/octet-stream": string;
        "image/png": string;
      };
    };
    responses: {
      /** @description Successful Response */
      200: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["CardSaved"];
        };
      };
      /** @description Not a card the engine can load */
      400: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Not Found */
      404: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Content Too Large */
      413: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Validation Error */
      422: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  get_card: {
    parameters: {
      query?: never;
      header?: never;
      path: {
        card_id: string;
      };
      cookie?: never;
    };
    requestBody?: never;
    responses: {
      /** @description Successful Response */
      200: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["CardDetail"];
        };
      };
      /** @description Not Found */
      404: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Validation Error */
      422: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  delete_card: {
    parameters: {
      query?: never;
      header?: never;
      path: {
        card_id: string;
      };
      cookie?: never;
    };
    requestBody?: never;
    responses: {
      /** @description Successful Response */
      200: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["CardDeleted"];
        };
      };
      /** @description Not Found */
      404: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Validation Error */
      422: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  get_card_analysis: {
    parameters: {
      query?: never;
      header?: never;
      path: {
        card_id: string;
      };
      cookie?: never;
    };
    requestBody?: never;
    responses: {
      /** @description Successful Response */
      200: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["CardAnalysisView"];
        };
      };
      /** @description Not Found */
      404: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Validation Error */
      422: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  put_card_analysis: {
    parameters: {
      query?: never;
      header?: never;
      path: {
        card_id: string;
      };
      cookie?: never;
    };
    requestBody: {
      content: {
        "application/json": components["schemas"]["AnalysisEdit"];
      };
    };
    responses: {
      /** @description Successful Response */
      200: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["AnalysisSaved"];
        };
      };
      /** @description Refused by ingestion's checks: nothing was written */
      400: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["EditRefused"];
        };
      };
      /** @description Not Found */
      404: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Validation Error */
      422: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  discard_card_analysis_edits: {
    parameters: {
      query?: never;
      header?: never;
      path: {
        card_id: string;
      };
      cookie?: never;
    };
    requestBody?: never;
    responses: {
      /** @description Successful Response */
      200: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["EditsDiscarded"];
        };
      };
      /** @description Not Found */
      404: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Validation Error */
      422: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  get_card_avatar: {
    parameters: {
      query?: never;
      header?: never;
      path: {
        card_id: string;
      };
      cookie?: never;
    };
    requestBody?: never;
    responses: {
      /** @description The card image */
      200: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "image/png": unknown;
        };
      };
      /** @description Not Found */
      404: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Validation Error */
      422: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  download_card: {
    parameters: {
      query?: {
        format?: "png" | "json";
      };
      header?: never;
      path: {
        card_id: string;
      };
      cookie?: never;
    };
    requestBody?: never;
    responses: {
      /** @description The card file */
      200: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": unknown;
          "image/png": unknown;
        };
      };
      /** @description Not Found */
      404: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Validation Error */
      422: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  put_card_image: {
    parameters: {
      query?: never;
      header?: never;
      path: {
        card_id: string;
      };
      cookie?: never;
    };
    requestBody: {
      content: {
        "image/png": string;
      };
    };
    responses: {
      /** @description Successful Response */
      200: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["CardSaved"];
        };
      };
      /** @description Not a card the engine can load */
      400: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Not Found */
      404: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Content Too Large */
      413: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Validation Error */
      422: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  list_prepared: {
    parameters: {
      query?: never;
      header?: never;
      path: {
        card_id: string;
      };
      cookie?: never;
    };
    requestBody?: never;
    responses: {
      /** @description Successful Response */
      200: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["PreparedEntry"][];
        };
      };
      /** @description Not Found */
      404: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Validation Error */
      422: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  get_prepared: {
    parameters: {
      query?: never;
      header?: never;
      path: {
        card_id: string;
        player_key: string;
        greeting: number;
      };
      cookie?: never;
    };
    requestBody?: never;
    responses: {
      /** @description Successful Response */
      200: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["SessionState"];
        };
      };
      /** @description Not Found */
      404: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Validation Error */
      422: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  put_prepared: {
    parameters: {
      query?: never;
      header?: never;
      path: {
        card_id: string;
        player_key: string;
        greeting: number;
      };
      cookie?: never;
    };
    requestBody: {
      content: {
        "application/json": components["schemas"]["PreparedEdit"];
      };
    };
    responses: {
      /** @description Successful Response */
      200: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["SessionState"];
        };
      };
      /** @description Refused by ingestion's checks: nothing was written */
      400: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["EditRefused"];
        };
      };
      /** @description Not Found */
      404: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Validation Error */
      422: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  discard_prepared_edits: {
    parameters: {
      query?: never;
      header?: never;
      path: {
        card_id: string;
        player_key: string;
        greeting: number;
      };
      cookie?: never;
    };
    requestBody?: never;
    responses: {
      /** @description Successful Response */
      200: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["EditsDiscarded"];
        };
      };
      /** @description Not Found */
      404: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Validation Error */
      422: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  get_card_raw: {
    parameters: {
      query?: never;
      header?: never;
      path: {
        card_id: string;
      };
      cookie?: never;
    };
    requestBody?: never;
    responses: {
      /** @description Successful Response */
      200: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["RawCard"];
        };
      };
      /** @description Not a card the engine can load */
      400: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Not Found */
      404: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Validation Error */
      422: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  put_card_raw: {
    parameters: {
      query?: never;
      header?: never;
      path: {
        card_id: string;
      };
      cookie?: never;
    };
    requestBody: {
      content: {
        "application/json": components["schemas"]["RawCard"];
      };
    };
    responses: {
      /** @description Successful Response */
      200: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["CardSaved"];
        };
      };
      /** @description Not a card the engine can load */
      400: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Not Found */
      404: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Validation Error */
      422: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  list_games: {
    parameters: {
      query?: never;
      header?: never;
      path?: never;
      cookie?: never;
    };
    requestBody?: never;
    responses: {
      /** @description Successful Response */
      200: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["GameSummary"][];
        };
      };
      /** @description Bad Request */
      400: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Not Found */
      404: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description A turn is running, or the game is in the wrong state */
      409: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description No usable model config */
      500: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
    };
  };
  create_game: {
    parameters: {
      query?: never;
      header?: never;
      path?: never;
      cookie?: never;
    };
    requestBody: {
      content: {
        "application/json": components["schemas"]["NewGame"];
      };
    };
    responses: {
      /** @description Successful Response */
      200: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["GameCreated"];
        };
      };
      /** @description Bad Request */
      400: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Not Found */
      404: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description A turn is running, or the game is in the wrong state */
      409: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Validation Error */
      422: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
      /** @description No usable model config */
      500: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
    };
  };
  list_commands: {
    parameters: {
      query?: never;
      header?: never;
      path?: never;
      cookie?: never;
    };
    requestBody?: never;
    responses: {
      /** @description Successful Response */
      200: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["CommandInfo"][];
        };
      };
      /** @description Bad Request */
      400: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Not Found */
      404: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description A turn is running, or the game is in the wrong state */
      409: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description No usable model config */
      500: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
    };
  };
  get_game: {
    parameters: {
      query?: {
        since?: number;
        epoch?: number;
      };
      header?: never;
      path: {
        game_id: string;
      };
      cookie?: never;
    };
    requestBody?: never;
    responses: {
      /** @description Successful Response */
      200: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["GameView"];
        };
      };
      /** @description Bad Request */
      400: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Not Found */
      404: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description A turn is running, or the game is in the wrong state */
      409: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Validation Error */
      422: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
      /** @description No usable model config */
      500: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
    };
  };
  get_book: {
    parameters: {
      query?: never;
      header?: never;
      path: {
        game_id: string;
      };
      cookie?: never;
    };
    requestBody?: never;
    responses: {
      /** @description Successful Response */
      200: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["Book"];
        };
      };
      /** @description Bad Request */
      400: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Not Found */
      404: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description A turn is running, or the game is in the wrong state */
      409: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Validation Error */
      422: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
      /** @description No usable model config */
      500: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
    };
  };
  edit_book_entry: {
    parameters: {
      query?: never;
      header?: never;
      path: {
        game_id: string;
        entry_id: number;
      };
      cookie?: never;
    };
    requestBody: {
      content: {
        "application/json": components["schemas"]["BookEdit"];
      };
    };
    responses: {
      /** @description Successful Response */
      200: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["BookEntry"];
        };
      };
      /** @description Bad Request */
      400: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Not Found */
      404: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description A turn is running, or the game is in the wrong state */
      409: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Validation Error */
      422: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
      /** @description No usable model config */
      500: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
    };
  };
  cancel_action: {
    parameters: {
      query?: never;
      header?: never;
      path: {
        game_id: string;
      };
      cookie?: never;
    };
    requestBody?: never;
    responses: {
      /** @description Successful Response */
      202: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["Accepted"];
        };
      };
      /** @description Bad Request */
      400: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Not Found */
      404: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description A turn is running, or the game is in the wrong state */
      409: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Validation Error */
      422: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
      /** @description No usable model config */
      500: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
    };
  };
  chapter_choice: {
    parameters: {
      query?: never;
      header?: never;
      path: {
        game_id: string;
      };
      cookie?: never;
    };
    requestBody: {
      content: {
        "application/json": components["schemas"]["ChapterRequest"];
      };
    };
    responses: {
      /** @description Successful Response */
      202: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["Accepted"];
        };
      };
      /** @description Bad Request */
      400: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Not Found */
      404: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description A turn is running, or the game is in the wrong state */
      409: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Validation Error */
      422: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
      /** @description No usable model config */
      500: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
    };
  };
  make_actor: {
    parameters: {
      query?: never;
      header?: never;
      path: {
        game_id: string;
        character_id: string;
      };
      cookie?: never;
    };
    requestBody: {
      content: {
        "application/json": components["schemas"]["MakeActorRequest"];
      };
    };
    responses: {
      /** @description Successful Response */
      202: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["Accepted"];
        };
      };
      /** @description Bad Request */
      400: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Not Found */
      404: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description A turn is running, or the game is in the wrong state */
      409: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Validation Error */
      422: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
      /** @description No usable model config */
      500: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
    };
  };
  run_command: {
    parameters: {
      query?: never;
      header?: never;
      path: {
        game_id: string;
      };
      cookie?: never;
    };
    requestBody: {
      content: {
        "application/json": components["schemas"]["CommandRequest"];
      };
    };
    responses: {
      /** @description Successful Response */
      202: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["CommandAccepted"];
        };
      };
      /** @description Bad Request */
      400: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Not Found */
      404: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description A turn is running, or the game is in the wrong state */
      409: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Validation Error */
      422: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
      /** @description No usable model config */
      500: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
    };
  };
  download_game: {
    parameters: {
      query?: {
        format?: "md" | "jsonl";
      };
      header?: never;
      path: {
        game_id: string;
      };
      cookie?: never;
    };
    requestBody?: never;
    responses: {
      /** @description The story as a file */
      200: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/jsonl": unknown;
          "text/markdown": unknown;
        };
      };
      /** @description Bad Request */
      400: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Not Found */
      404: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description A turn is running, or the game is in the wrong state */
      409: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Validation Error */
      422: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
      /** @description No usable model config */
      500: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
    };
  };
  step_calls: {
    parameters: {
      query?: never;
      header?: never;
      path: {
        game_id: string;
        entry_id: number;
      };
      cookie?: never;
    };
    requestBody?: never;
    responses: {
      /** @description Successful Response */
      200: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["LLMCall"][];
        };
      };
      /** @description Bad Request */
      400: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Not Found */
      404: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description A turn is running, or the game is in the wrong state */
      409: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Validation Error */
      422: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
      /** @description No usable model config */
      500: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
    };
  };
  step_record: {
    parameters: {
      query?: never;
      header?: never;
      path: {
        game_id: string;
        entry_id: number;
      };
      cookie?: never;
    };
    requestBody?: never;
    responses: {
      /** @description Successful Response */
      200: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["StepRecord"];
        };
      };
      /** @description Bad Request */
      400: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Not Found */
      404: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description A turn is running, or the game is in the wrong state */
      409: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Validation Error */
      422: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
      /** @description No usable model config */
      500: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
    };
  };
  edit_entry: {
    parameters: {
      query?: never;
      header?: never;
      path: {
        game_id: string;
        entry_id: number;
      };
      cookie?: never;
    };
    requestBody: {
      content: {
        "application/json": components["schemas"]["EditRequest"];
      };
    };
    responses: {
      /** @description Successful Response */
      200: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["EditResult"];
        };
      };
      /** @description Bad Request */
      400: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Not Found */
      404: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description A turn is running, or the game is in the wrong state */
      409: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Validation Error */
      422: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
      /** @description No usable model config */
      500: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
    };
  };
  game_events: {
    parameters: {
      query?: {
        since?: number;
        epoch?: number;
      };
      header?: never;
      path: {
        game_id: string;
      };
      cookie?: never;
    };
    requestBody?: never;
    responses: {
      /** @description Successful Response */
      200: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "text/event-stream": unknown;
        };
      };
      /** @description Bad Request */
      400: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Not Found */
      404: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Conflict */
      409: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Validation Error */
      422: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
      /** @description Internal Server Error */
      500: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
    };
  };
  game_facts: {
    parameters: {
      query?: never;
      header?: never;
      path: {
        game_id: string;
      };
      cookie?: never;
    };
    requestBody?: never;
    responses: {
      /** @description Successful Response */
      200: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["GameFacts"];
        };
      };
      /** @description Bad Request */
      400: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Not Found */
      404: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description A turn is running, or the game is in the wrong state */
      409: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Validation Error */
      422: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
      /** @description No usable model config */
      500: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
    };
  };
  fork_game: {
    parameters: {
      query?: never;
      header?: never;
      path: {
        game_id: string;
      };
      cookie?: never;
    };
    requestBody: {
      content: {
        "application/json": components["schemas"]["ForkRequest"];
      };
    };
    responses: {
      /** @description Successful Response */
      200: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ForkResult"];
        };
      };
      /** @description Bad Request */
      400: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Not Found */
      404: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description A turn is running, or the game is in the wrong state */
      409: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Validation Error */
      422: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
      /** @description No usable model config */
      500: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
    };
  };
  edit_gauge: {
    parameters: {
      query?: never;
      header?: never;
      path: {
        game_id: string;
        gauge_id: string;
      };
      cookie?: never;
    };
    requestBody: {
      content: {
        "application/json": components["schemas"]["GaugeEdit"];
      };
    };
    responses: {
      /** @description Successful Response */
      200: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["GaugeEdited"];
        };
      };
      /** @description Bad Request */
      400: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Not Found */
      404: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description A turn is running, or the game is in the wrong state */
      409: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Validation Error */
      422: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
      /** @description No usable model config */
      500: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
    };
  };
  get_game_portrait: {
    parameters: {
      query?: never;
      header?: never;
      path: {
        game_id: string;
      };
      cookie?: never;
    };
    requestBody?: never;
    responses: {
      /** @description The image */
      200: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "image/jpeg": unknown;
          "image/png": unknown;
          "image/webp": unknown;
        };
      };
      /** @description Bad Request */
      400: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Not Found */
      404: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description A turn is running, or the game is in the wrong state */
      409: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Validation Error */
      422: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
      /** @description No usable model config */
      500: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
    };
  };
  reroll: {
    parameters: {
      query?: never;
      header?: never;
      path: {
        game_id: string;
      };
      cookie?: never;
    };
    requestBody?: never;
    responses: {
      /** @description Successful Response */
      202: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["RerollAccepted"];
        };
      };
      /** @description Bad Request */
      400: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Not Found */
      404: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description A turn is running, or the game is in the wrong state */
      409: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Validation Error */
      422: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
      /** @description No usable model config */
      500: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
    };
  };
  retry_start: {
    parameters: {
      query?: never;
      header?: never;
      path: {
        game_id: string;
      };
      cookie?: never;
    };
    requestBody?: never;
    responses: {
      /** @description Successful Response */
      202: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["Accepted"];
        };
      };
      /** @description Bad Request */
      400: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Not Found */
      404: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description A turn is running, or the game is in the wrong state */
      409: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Validation Error */
      422: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
      /** @description No usable model config */
      500: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
    };
  };
  swipe: {
    parameters: {
      query?: never;
      header?: never;
      path: {
        game_id: string;
      };
      cookie?: never;
    };
    requestBody: {
      content: {
        "application/json": components["schemas"]["SwipeRequest"];
      };
    };
    responses: {
      /** @description Successful Response */
      200: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["SwipeResult"];
        };
      };
      /** @description Bad Request */
      400: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Not Found */
      404: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description A turn is running, or the game is in the wrong state */
      409: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Validation Error */
      422: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
      /** @description No usable model config */
      500: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
    };
  };
  take_turn: {
    parameters: {
      query?: never;
      header?: never;
      path: {
        game_id: string;
      };
      cookie?: never;
    };
    requestBody: {
      content: {
        "application/json": components["schemas"]["TurnRequest"];
      };
    };
    responses: {
      /** @description Successful Response */
      202: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["TurnAccepted"];
        };
      };
      /** @description Bad Request */
      400: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Not Found */
      404: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description A turn is running, or the game is in the wrong state */
      409: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Validation Error */
      422: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
      /** @description No usable model config */
      500: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
    };
  };
  undo: {
    parameters: {
      query?: never;
      header?: never;
      path: {
        game_id: string;
      };
      cookie?: never;
    };
    requestBody?: never;
    responses: {
      /** @description Successful Response */
      200: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["UndoResult"];
        };
      };
      /** @description Bad Request */
      400: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Not Found */
      404: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description A turn is running, or the game is in the wrong state */
      409: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Validation Error */
      422: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
      /** @description No usable model config */
      500: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
    };
  };
  game_usage: {
    parameters: {
      query?: never;
      header?: never;
      path: {
        game_id: string;
      };
      cookie?: never;
    };
    requestBody?: never;
    responses: {
      /** @description Successful Response */
      200: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["GameUsage"];
        };
      };
      /** @description Bad Request */
      400: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Not Found */
      404: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description A turn is running, or the game is in the wrong state */
      409: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Validation Error */
      422: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
      /** @description No usable model config */
      500: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
    };
  };
  start_ingest: {
    parameters: {
      query?: never;
      header?: never;
      path?: never;
      cookie?: never;
    };
    requestBody: {
      content: {
        "application/json": components["schemas"]["IngestRequest"];
      };
    };
    responses: {
      /** @description Successful Response */
      200: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["IngestStarted"];
        };
      };
      /** @description Bad Request */
      400: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Not Found */
      404: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Validation Error */
      422: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
      /** @description Internal Server Error */
      500: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
    };
  };
  get_job: {
    parameters: {
      query?: never;
      header?: never;
      path: {
        job_id: string;
      };
      cookie?: never;
    };
    requestBody?: never;
    responses: {
      /** @description Successful Response */
      200: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["JobStatus"];
        };
      };
      /** @description Not Found */
      404: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Validation Error */
      422: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  cancel_job: {
    parameters: {
      query?: never;
      header?: never;
      path: {
        job_id: string;
      };
      cookie?: never;
    };
    requestBody?: never;
    responses: {
      /** @description Successful Response */
      200: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["JobStatus"];
        };
      };
      /** @description Not Found */
      404: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Conflict */
      409: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Validation Error */
      422: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  get_models_status: {
    parameters: {
      query?: {
        refresh?: boolean;
      };
      header?: never;
      path?: never;
      cookie?: never;
    };
    requestBody?: never;
    responses: {
      /** @description Successful Response */
      200: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ModelsStatus"];
        };
      };
      /** @description Not Found */
      404: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Validation Error */
      422: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
      /** @description Internal Server Error */
      500: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
    };
  };
  list_players: {
    parameters: {
      query?: never;
      header?: never;
      path?: never;
      cookie?: never;
    };
    requestBody?: never;
    responses: {
      /** @description Successful Response */
      200: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["PlayerEntry"][];
        };
      };
      /** @description Bad Request */
      400: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Not Found */
      404: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
    };
  };
  put_player: {
    parameters: {
      query?: never;
      header?: never;
      path: {
        slug: string;
      };
      cookie?: never;
    };
    requestBody: {
      content: {
        "application/json": components["schemas"]["PlayerProfile-Input"];
      };
    };
    responses: {
      /** @description Successful Response */
      200: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["PlayerSaved"];
        };
      };
      /** @description Bad Request */
      400: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Not Found */
      404: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Validation Error */
      422: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  delete_player: {
    parameters: {
      query?: never;
      header?: never;
      path: {
        slug: string;
      };
      cookie?: never;
    };
    requestBody?: never;
    responses: {
      /** @description Successful Response */
      200: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["PlayerDeleted"];
        };
      };
      /** @description Bad Request */
      400: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Not Found */
      404: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Validation Error */
      422: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  get_portrait: {
    parameters: {
      query?: never;
      header?: never;
      path: {
        slug: string;
      };
      cookie?: never;
    };
    requestBody?: never;
    responses: {
      /** @description The image */
      200: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "image/jpeg": unknown;
          "image/png": unknown;
          "image/webp": unknown;
        };
      };
      /** @description Bad Request */
      400: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Not Found */
      404: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Validation Error */
      422: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  put_portrait: {
    parameters: {
      query?: never;
      header?: never;
      path: {
        slug: string;
      };
      cookie?: never;
    };
    requestBody: {
      content: {
        "image/jpeg": string;
        "image/png": string;
        "image/webp": string;
      };
    };
    responses: {
      /** @description Successful Response */
      200: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["PortraitSaved"];
        };
      };
      /** @description Bad Request */
      400: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Not Found */
      404: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Content Too Large */
      413: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Validation Error */
      422: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  delete_portrait: {
    parameters: {
      query?: never;
      header?: never;
      path: {
        slug: string;
      };
      cookie?: never;
    };
    requestBody?: never;
    responses: {
      /** @description Successful Response */
      200: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["PortraitSaved"];
        };
      };
      /** @description Bad Request */
      400: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Not Found */
      404: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Validation Error */
      422: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  prepare: {
    parameters: {
      query?: never;
      header?: never;
      path?: never;
      cookie?: never;
    };
    requestBody: {
      content: {
        "application/json": components["schemas"]["PrepareRequest"];
      };
    };
    responses: {
      /** @description Successful Response */
      200: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["JobStatus"];
        };
      };
      /** @description Bad Request */
      400: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Not Found */
      404: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Validation Error */
      422: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
      /** @description Internal Server Error */
      500: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
    };
  };
  list_runs: {
    parameters: {
      query?: never;
      header?: never;
      path?: never;
      cookie?: never;
    };
    requestBody?: never;
    responses: {
      /** @description Successful Response */
      200: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["RunSummary"][];
        };
      };
      /** @description Not Found */
      404: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
    };
  };
  get_run: {
    parameters: {
      query?: never;
      header?: never;
      path: {
        run_id: string;
      };
      cookie?: never;
    };
    requestBody?: never;
    responses: {
      /** @description Successful Response */
      200: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["RunDetail"];
        };
      };
      /** @description Not Found */
      404: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Validation Error */
      422: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
  get_settings: {
    parameters: {
      query?: never;
      header?: never;
      path?: never;
      cookie?: never;
    };
    requestBody?: never;
    responses: {
      /** @description Successful Response */
      200: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["SettingsForm"];
        };
      };
      /** @description Bad Request */
      400: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
    };
  };
  put_settings: {
    parameters: {
      query?: never;
      header?: never;
      path?: never;
      cookie?: never;
    };
    requestBody: {
      content: {
        "application/json": components["schemas"]["SettingsForm"];
      };
    };
    responses: {
      /** @description Successful Response */
      200: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["SettingsForm"];
        };
      };
      /** @description Bad Request */
      400: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["ErrorDetail"];
        };
      };
      /** @description Validation Error */
      422: {
        headers: {
          [name: string]: unknown;
        };
        content: {
          "application/json": components["schemas"]["HTTPValidationError"];
        };
      };
    };
  };
}
