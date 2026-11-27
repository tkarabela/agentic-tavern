import { defineStore } from "pinia";
import { computed, reactive, ref, watch } from "vue";

import { call, client, errorMessage, putFile } from "@/api/client";
import type {
  CardDetail,
  CardSummary,
  GameSummary,
  PlayerEntry,
  PlayerProfile,
  RunSummary,
  SessionState,
} from "@/api/types";
import { DEFAULT_PLAYER, freeSlug, samePlayer, toProfile, trimmed } from "@/lib/player";
import { stage } from "@/lib/session";
import { storageGet, storageSet } from "@/lib/storage";

import { useModelsStore } from "./models";

export const SUBTABS = [
  ["overview", "Overview"],
  ["cast", "Cast"],
  ["player", "Player"],
  ["arc", "Director arc"],
  ["events", "Events"],
  ["raw", "Raw card"],
  ["trace", "Trace"],
  ["json", "JSON"],
] as const;
export type SubTab = (typeof SUBTABS)[number][0];

const PLAYER_KEY = "tavern.player";
const portraitPath = (slug: string): string => `/api/players/${encodeURIComponent(slug)}/portrait`;
const POLL_MS = 1500;

/** The ingestion inspector: cards, the loaded run's ingested states, the player form, saved players. */
export const useInspectorStore = defineStore("inspector", () => {
  const models = useModelsStore();

  const status = ref(""); // the line in the top bar
  const cards = ref<CardSummary[]>([]);
  const states = ref<Record<string, SessionState>>({});
  const selected = ref<string | null>(null);
  const sub = ref<SubTab>("overview");
  const rawCards = ref<Record<string, CardDetail>>({});
  const openings = ref<Record<string, number>>({}); // card id -> chosen opening (0 = the first message)
  const games = ref<GameSummary[] | null>(null);

  const players = ref<PlayerEntry[]>([]);
  const playerSlug = ref("");
  const player = reactive<PlayerProfile>(
    toProfile(storageGet<Partial<PlayerProfile>>(PLAYER_KEY, DEFAULT_PLAYER)),
  );
  const forceRefresh = ref(false);

  const runs = ref<RunSummary[]>([]);
  const runId = ref<string | null>(null);
  const runPlayer = ref<PlayerProfile | null>(null);
  const ingesting = ref(false);
  let pollTimer: ReturnType<typeof setTimeout> | undefined;

  // the form's draft survives reloads
  watch(player, (p) => {
    storageSet(PLAYER_KEY, p);
  });

  const savedPlayer = computed(() => players.value.find((p) => p.slug === playerSlug.value) ?? null);
  const portraitVersion = ref(0); // bumped on every portrait change, so the <img> fetches the new image
  /** The selected saved player's portrait, or null when there is no saved player or they have no portrait. */
  const portraitUrl = computed(() => {
    const p = savedPlayer.value;
    return p?.portrait ? `${portraitPath(p.slug)}?v=${String(portraitVersion.value)}` : null;
  });
  const selectedCard = computed(() => cards.value.find((c) => c.card_id === selected.value) ?? null);
  const runNote = computed(() => {
    if (runId.value && samePlayer(runPlayer.value, player)) {
      return `Ingesting adds to run ${runId.value} (same player).`;
    }
    return `Ingesting starts a new run${runId.value ? " (the player differs from the loaded run)." : "."}`;
  });

  function fillPlayer(profile: PlayerProfile): void {
    Object.assign(player, toProfile(profile));
  }

  function applyStates(list: SessionState[]): void {
    for (const s of list) states.value[s.card_id] = s;
    if (!selected.value || !states.value[selected.value]) {
      selected.value = list[0]?.card_id ?? selected.value;
    }
  }

  // --- loading ------------------------------------------------------------------------------------------

  let initialized = false;

  /** Load everything on the first visit; coming back from a game, only the games list (it may have grown). */
  async function init(): Promise<void> {
    if (initialized) {
      await refreshGames();
      return;
    }
    const [loaded] = await Promise.all([call(client.GET("/api/cards")), refreshPlayers(), refreshRuns()]);
    initialized = true; // a failed first load is retried on the next visit
    // with an empty library the form holds the last-used (or default) player, offered as "unsaved" until Save
    playerSlug.value = players.value.find((p) => samePlayer(p.profile, player))?.slug ?? "";
    cards.value = loaded.cards;
    const errors = Object.entries(loaded.errors);
    if (errors.length) status.value = "Card errors: " + errors.map(([f, e]) => `${f}: ${e}`).join("; ");
    selected.value = loaded.cards[0]?.card_id ?? null;
    await refreshGames();
  }

  async function refreshPlayers(): Promise<void> {
    players.value = await call(client.GET("/api/players"));
  }

  async function refreshRuns(): Promise<void> {
    runs.value = await call(client.GET("/api/runs"));
  }

  async function refreshGames(): Promise<void> {
    games.value = await call(client.GET("/api/games"));
  }

  const rawRequested = new Set<string>();

  /** Fetch the card's full data (raw fields, openings) into `rawCards`, once. */
  function loadRawCard(cardId: string): void {
    if (rawRequested.has(cardId)) return;
    rawRequested.add(cardId);
    call(client.GET("/api/cards/{card_id}", { params: { path: { card_id: cardId } } })).then(
      (data) => (rawCards.value[cardId] = data),
      (e: unknown) => {
        rawRequested.delete(cardId);
        status.value = errorMessage(e);
      },
    );
  }

  async function loadRun(id: string): Promise<void> {
    if (!id) return;
    const run = await call(client.GET("/api/runs/{run_id}", { params: { path: { run_id: id } } }));
    states.value = {};
    runId.value = id;
    runPlayer.value = run.player;
    fillPlayer(run.player);
    playerSlug.value = players.value.find((p) => samePlayer(p.profile, run.player))?.slug ?? "";
    applyStates(run.states);
    status.value = `Loaded run ${id} (player: ${run.player.name})`;
  }

  // --- saved players ------------------------------------------------------------------------------------

  async function choosePlayer(slug: string): Promise<void> {
    playerSlug.value = slug;
    const p = players.value.find((x) => x.slug === slug);
    if (!p) return;
    fillPlayer(p.profile);
    const run = runs.value.find((r) => samePlayer(r.player, p.profile)); // runs are newest first
    if (run) {
      await loadRun(run.run_id);
    } else {
      runId.value = null;
      runPlayer.value = null;
      states.value = {};
      status.value = `${p.profile.name} has no ingested runs yet.`;
    }
  }

  async function savePlayer(asNew: boolean): Promise<void> {
    const profile = trimmed(player);
    if (!profile.name) {
      status.value = "The player needs a name.";
      return;
    }
    const taken = players.value.map((p) => p.slug);
    const slug = asNew || !playerSlug.value ? freeSlug(profile.name, taken) : playerSlug.value;
    await call(client.PUT("/api/players/{slug}", { params: { path: { slug } }, body: profile }));
    playerSlug.value = slug;
    await refreshPlayers();
    status.value = `Saved player ${profile.name}.`;
  }

  async function setPortrait(file: File): Promise<void> {
    const slug = playerSlug.value;
    if (!slug) return;
    await putFile(portraitPath(slug), file);
    portraitVersion.value++;
    await refreshPlayers();
    status.value = "Saved the portrait.";
  }

  async function removePortrait(): Promise<void> {
    const slug = playerSlug.value;
    if (!slug) return;
    await call(client.DELETE("/api/players/{slug}/portrait", { params: { path: { slug } } }));
    portraitVersion.value++;
    await refreshPlayers();
    status.value = "Removed the portrait.";
  }

  async function deletePlayer(): Promise<void> {
    const slug = playerSlug.value;
    if (!slug) return;
    await call(client.DELETE("/api/players/{slug}", { params: { path: { slug } } }));
    playerSlug.value = "";
    await refreshPlayers();
  }

  // --- ingestion and games ------------------------------------------------------------------------------

  async function startIngest(cardIds: string[] | null = null): Promise<void> {
    if (ingesting.value) return;
    const profile = trimmed(player);
    ingesting.value = true;
    try {
      const r = await call(
        client.POST("/api/ingest", {
          body: {
            player: profile,
            force_refresh: forceRefresh.value,
            card_ids: cardIds,
            run_id: runId.value,
            player_slug: playerSlug.value || null, // its portrait goes into the run and the games
          },
        }),
      );
      if (!r.added_to_run) states.value = {}; // a new run: the old run's cards belong to another player/run
      runId.value = r.run_id;
      runPlayer.value = profile;
      status.value = `Run ${r.run_id}: ingesting${r.added_to_run ? " (adding to this run)" : ""}…`;
      await poll(r.job_id);
    } catch (e) {
      status.value = `Error: ${errorMessage(e)}`;
      ingesting.value = false;
    }
  }

  async function poll(jobId: string): Promise<void> {
    clearTimeout(pollTimer);
    try {
      const job = await call(client.GET("/api/jobs/{job_id}", { params: { path: { job_id: jobId } } }));
      applyStates(job.states);
      const done = job.states.filter((s) => stage(s, "validate")?.status === "done" || s.error).length;
      status.value =
        `Run ${job.run_id}: ${String(done)}/${String(job.states.length)} cards finished` +
        (job.done ? "" : "…") +
        (job.error ? ` — ${job.error}` : "");
      if (job.done) {
        ingesting.value = false;
        await refreshRuns();
        return;
      }
    } catch (e) {
      status.value = `Polling error: ${errorMessage(e)}`;
    }
    pollTimer = setTimeout(() => void poll(jobId), POLL_MS);
  }

  /** Start a game from the card's ingested session; its id, or null (the reason is in the status line). */
  async function startGame(cardId: string): Promise<string | null> {
    const s = states.value[cardId];
    if (!s) return null;
    try {
      const { game_id } = await call(
        client.POST("/api/games", {
          body: {
            run_id: s.run_id,
            card_id: cardId,
            greeting: openings.value[cardId] ?? 0,
            mode: "staged",
            player: "",
          },
        }),
      );
      return game_id;
    } catch (e) {
      status.value = `Could not start game: ${errorMessage(e)}`;
      void models.check(true);
      return null;
    }
  }

  /** Start a chat game (TASK-047) of the card for the selected saved player: no ingestion, the card's own text. */
  async function startChat(cardId: string): Promise<string | null> {
    if (!playerSlug.value) {
      status.value = "Save the player first: a chat game is played by a saved player.";
      return null;
    }
    try {
      const { game_id } = await call(
        client.POST("/api/games", {
          body: {
            run_id: "",
            card_id: cardId,
            mode: "chat",
            player: playerSlug.value,
            greeting: openings.value[cardId] ?? 0,
          },
        }),
      );
      return game_id;
    } catch (e) {
      status.value = `Could not start the chat: ${errorMessage(e)}`;
      void models.check(true);
      return null;
    }
  }

  return {
    status,
    cards,
    states,
    selected,
    sub,
    openings,
    games,
    players,
    playerSlug,
    player,
    forceRefresh,
    runs,
    runId,
    ingesting,
    savedPlayer,
    selectedCard,
    runNote,
    init,
    rawCards,
    loadRawCard,
    loadRun,
    choosePlayer,
    savePlayer,
    deletePlayer,
    portraitUrl,
    setPortrait,
    removePortrait,
    startIngest,
    startGame,
    startChat,
  };
});
