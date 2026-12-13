import { defineStore } from "pinia";
import { computed, ref } from "vue";

import { call, client, errorMessage } from "@/api/client";
import type { BaseView, EntryView, GameView, GameWorld, ModelsInfo, Readout } from "@/api/types";
import { mergeEntries } from "@/lib/game";

import { useModelsStore } from "./models";

/** How long to wait before trying again after the connection failed. */
const RETRY_MS = 2000;

/** The URL of a game's event stream (GET /api/games/{game_id}/events), resuming after `since` within `epoch`. */
export const eventsUrl = (gameId: string, since: number, epoch: number): string =>
  `/api/games/${encodeURIComponent(gameId)}/events?since=${String(since)}&epoch=${String(epoch)}`;

/** One open game: its transcript and world, kept current by its event stream, and the player's actions on it. */
export const useGameStore = defineStore("game", () => {
  const models = useModelsStore();

  const id = ref<string | null>(null);
  const seq = ref(0);
  const epoch = ref(-1);
  const entries = ref<EntryView[]>([]);
  const world = ref<GameWorld | null>(null);
  /** TASK-051: what the engine reads from the world (sent with it; empty in a chat game). */
  const readout = ref<Readout | null>(null);
  const base = ref<BaseView | null>(null);
  const modelsInfo = ref<ModelsInfo | null>(null);
  const busy = ref(false);
  const currentStep = ref("");
  const openingMissing = ref(false);
  const playerPortrait = ref(false); // GET /api/games/{id}/portrait serves the player's image
  /** TASK-066: the turns a fork can start from (their state is kept); sent with the world. */
  const forkTurns = ref<number[]>([]);
  const connectionError = ref<string | null>(null);
  const notices = ref<string[]>([]); // failed actions, shown below the transcript until the next full reload
  /** A message taken back by Undo (or a cancelled turn), for the reply box to pick up (and clear). */
  const draft = ref<string | null>(null);
  /** TASK-104.2: the message of the turn running now, handed back if it is cancelled. */
  let sending: string | null = null;
  let source: EventSource | undefined;
  let retry: ReturnType<typeof setTimeout> | undefined;
  let applied = 0; // views taken in so far

  const streaming = computed(() => entries.value.some((e) => e.streaming));
  /** A chat game (TASK-047): the raw chat and one writer call a turn; no world state to show. */
  const isChat = computed(() => world.value?.mode === "chat");
  /** TASK-048: a chat game's book (null in a staged game). */
  const book = computed(() => world.value?.chat?.book ?? null);
  /** The cast: the card's characters, then the people introduced in play (0.4.1). */
  const characters = computed(() => [...(base.value?.characters ?? []), ...(world.value?.extras ?? [])]);
  /** The card's character when it is the only primary one: their avatar is the card's image. */
  const cardCharacter = computed(() => {
    const primaries = characters.value.filter((c) => c.role === "primary");
    return primaries.length === 1 ? primaries[0]?.id : undefined;
  });

  function nameOf(cid: string): string {
    if (cid === "player") return world.value?.player.name ?? "Player";
    return characters.value.find((c) => c.id === cid)?.name ?? cid;
  }

  function open(gameId: string | null): void {
    close();
    id.value = gameId;
    seq.value = 0;
    epoch.value = -1;
    entries.value = [];
    world.value = base.value = modelsInfo.value = readout.value = null;
    busy.value = openingMissing.value = playerPortrait.value = false;
    forkTurns.value = [];
    currentStep.value = "";
    draft.value = null;
    notices.value = [];
    connectionError.value = null;
    if (gameId) connect();
  }

  function close(): void {
    clearTimeout(retry);
    retry = undefined;
    source?.close();
    source = undefined;
    id.value = null;
  }

  /** Take in what changed: an event from the stream, or a GET after the connection failed. */
  function apply(view: GameView): void {
    applied++;
    const failed =
      busy.value && !view.busy && view.entries.some((e) => e.kind === "system" && /failed/i.test(e.text));
    entries.value = mergeEntries(entries.value, view);
    if (view.full) {
      base.value = view.base;
      playerPortrait.value = view.player_portrait ?? false;
      notices.value = [];
    }
    if (view.world) {
      // left out of events while it has not changed, and the readout with it
      world.value = view.world;
      readout.value = view.readout ?? null;
    }
    if (view.fork_turns) forkTurns.value = view.fork_turns;
    seq.value = view.seq;
    epoch.value = view.epoch;
    modelsInfo.value = view.models;
    busy.value = view.busy;
    if (!view.busy) sending = null;
    currentStep.value = view.current_step;
    openingMissing.value = view.opening_missing;
    if (failed) void models.check(true); // a failed turn may mean a model went offline
  }

  /** Follow the game's event stream from where we are. */
  function connect(): void {
    const gameId = id.value;
    if (!gameId) return;
    const es = new EventSource(eventsUrl(gameId, seq.value, epoch.value));
    source = es;
    es.onmessage = (ev: MessageEvent<string>) => {
      if (source !== es) return;
      connectionError.value = null;
      apply(JSON.parse(ev.data) as GameView);
    };
    // EventSource would reconnect by itself, but from the URL's (first) `since`; and a refused stream
    // (an unknown game) says nothing of why. Resync with a GET instead, which also tells what is wrong.
    es.onerror = () => {
      if (source !== es) return;
      es.close();
      source = undefined;
      void resync(gameId);
    };
  }

  async function resync(gameId: string): Promise<void> {
    try {
      const view = await call(
        client.GET("/api/games/{game_id}", {
          params: { path: { game_id: gameId }, query: { since: seq.value, epoch: epoch.value } },
        }),
      );
      if (id.value !== gameId) return; // another game was opened meanwhile
      apply(view);
      connectionError.value = null;
      connect();
    } catch (e) {
      if (id.value !== gameId) return;
      connectionError.value = errorMessage(e);
      retry = setTimeout(() => void resync(gameId), RETRY_MS);
    }
  }

  /** Run an action (its effects arrive through the stream). `startsWork`: it starts a background job. */
  async function act(request: () => Promise<unknown>, startsWork: boolean): Promise<boolean> {
    if (busy.value || !id.value) return false;
    const before = applied;
    try {
      await request();
      // busy until the stream says otherwise; unless it already has (a turn can fail before the response is in)
      if (startsWork && applied === before) busy.value = true;
      return true;
    } catch (e) {
      notices.value.push(errorMessage(e));
      void models.check(true);
      return false;
    }
  }

  const path = () => ({ path: { game_id: id.value ?? "" } });

  async function send(text: string): Promise<boolean> {
    sending = text; // before the request: the stream may say the turn is over before it answers
    const sent = await act(
      () => call(client.POST("/api/games/{game_id}/turn", { params: path(), body: { text } })),
      true,
    );
    if (!sent) sending = null;
    return sent;
  }
  /** TASK-104.2: stop the running action (a turn, a chapter choice, a reroll, the opening, Make actor); the game
   * goes back to where it was before it, and a cancelled turn's message goes back into the reply box. */
  async function cancel(): Promise<boolean> {
    if (!busy.value || !id.value) return false;
    const text = sending; // the stream may end the turn before the answer comes
    try {
      await call(client.POST("/api/games/{game_id}/cancel", { params: path() }));
      if (text !== null) draft.value = text;
      sending = null;
      return true;
    } catch (e) {
      notices.value.push(errorMessage(e));
      return false;
    }
  }
  const choose = (choice: "end" | "continue") =>
    act(() => call(client.POST("/api/games/{game_id}/chapter", { params: path(), body: { choice } })), true);
  /** Roll back the last turn; the player's message of it goes to `draft`, to be edited and sent again. */
  async function undo(): Promise<boolean> {
    const turn = world.value?.turn;
    const said = entries.value.filter((e) => e.kind === "player" && e.turn === turn).at(-1)?.text;
    const done = await act(() => call(client.POST("/api/games/{game_id}/undo", { params: path() })), false);
    if (done && said) draft.value = said;
    return done;
  }
  const reroll = () => act(() => call(client.POST("/api/games/{game_id}/reroll", { params: path() })), true);
  const retryStart = () =>
    act(() => call(client.POST("/api/games/{game_id}/retry-start", { params: path() })), true);
  const swipe = (index: number) =>
    act(() => call(client.POST("/api/games/{game_id}/swipe", { params: path(), body: { index } })), false);
  /** Rewrite a message of a chat game, the player's or the writer's (later turns are built on the new text). */
  const edit = (entryId: number, text: string) =>
    act(
      () =>
        call(
          client.POST("/api/games/{game_id}/entries/{entry_id}/edit", {
            params: { path: { game_id: id.value ?? "", entry_id: entryId } },
            body: { text },
          }),
        ),
      false,
    );
  /** TASK-048.7: change an entry of a chat game's book (an edit of its text locks it against the keeper). */
  const editBook = (entryId: number, changes: Record<string, unknown>) =>
    act(
      () =>
        call(
          client.PATCH("/api/games/{game_id}/book/{entry_id}", {
            params: { path: { game_id: id.value ?? "", entry_id: entryId } },
            body: changes,
          }),
        ),
      false,
    );
  /** Give a person introduced in play an actor of their own; `brief` (the player's description) is canon. */
  /** TASK-116.1: a slash command ("/close-chapter", "/add-character <description>"); never sent as a turn. */
  const command = (text: string) =>
    act(() => call(client.POST("/api/games/{game_id}/command", { params: path(), body: { text } })), true);
  const makeActor = (characterId: string, brief: string) =>
    act(
      () =>
        call(
          client.POST("/api/games/{game_id}/characters/{character_id}/make-actor", {
            params: { path: { game_id: id.value ?? "", character_id: characterId } },
            body: { brief },
          }),
        ),
      true,
    );

  /** Copy the game (as it stands after `turn`, or now) into a new game, opened in a new tab. */
  async function fork(turn: number | null = null): Promise<void> {
    if (busy.value || !id.value) return;
    // open the tab synchronously (popup blockers allow it inside the click), then point it at the fork
    const tab = window.open("about:blank", "_blank");
    try {
      const r = await call(
        client.POST("/api/games/{game_id}/fork", { params: path(), body: turn === null ? {} : { turn } }),
      );
      const url = `/play?game=${encodeURIComponent(r.game_id)}`;
      if (tab) tab.location.href = url;
      else window.location.href = url;
    } catch (e) {
      tab?.close();
      notices.value.push(errorMessage(e));
    }
  }

  return {
    id,
    entries,
    world,
    readout,
    base,
    modelsInfo,
    busy,
    currentStep,
    openingMissing,
    playerPortrait,
    forkTurns,
    connectionError,
    notices,
    draft,
    streaming,
    isChat,
    book,
    characters,
    cardCharacter,
    nameOf,
    open,
    close,
    send,
    cancel,
    choose,
    undo,
    reroll,
    retryStart,
    swipe,
    makeActor,
    command,
    edit,
    editBook,
    fork,
  };
});
