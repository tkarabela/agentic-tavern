<script setup lang="ts">
// TASK-104.1: what ingestion made of a card: step 1 (the card alone: its analysis and characters), and step 2 for a
// player and an opening (the player's integration, the director's threads, opening scene and arc). Each is cached;
// Prepare runs what is missing, and can be cancelled.
import { type Component, computed, onBeforeUnmount, ref, watch } from "vue";

import { ApiError, call, client, errorMessage } from "@/api/client";
import type { CardAnalysisView, CardSummary, JobStatus, PreparedEntry, SessionState } from "@/api/types";
import StageDots from "@/components/common/StageDots.vue";
import { cancelJob, followJob } from "@/lib/jobs";
import { toProfile } from "@/lib/player";
import { useLibraryStore } from "@/stores/library";

import ArcTab from "./analysis/ArcTab.vue";
import CastTab from "./analysis/CastTab.vue";
import EventsTab from "./analysis/EventsTab.vue";
import JsonTab from "./analysis/JsonTab.vue";
import OverviewTab from "./analysis/OverviewTab.vue";
import PlayerTab from "./analysis/PlayerTab.vue";
import TraceTab from "./analysis/TraceTab.vue";

const props = defineProps<{ card: CardSummary }>();
const library = useLibraryStore();

const TABS = [
  ["overview", "Overview", OverviewTab],
  ["cast", "Cast", CastTab],
  ["player", "Player", PlayerTab],
  ["arc", "Director arc", ArcTab],
  ["events", "Events", EventsTab],
  ["trace", "Trace", TraceTab],
  ["json", "JSON", JsonTab],
] as const satisfies readonly (readonly [string, string, Component])[];
type Tab = (typeof TABS)[number][0];
const tab = ref<Tab>("overview");
const tabComponent = computed(() => TABS.find(([k]) => k === tab.value)?.[2] ?? OverviewTab);

const analysis = ref<CardAnalysisView | null>(null);
const prepared = ref<PreparedEntry[]>([]);
const view = ref(""); // "" step 1 only; else "<player_key>/<greeting>"
const state = ref<SessionState | null>(null);
const message = ref("");
const playerSlug = ref("");
const greeting = ref(0);
const job = ref<JobStatus | null>(null);
let left = false;
onBeforeUnmount(() => (left = true));

const cardPath = () => ({ path: { card_id: props.card.card_id } });

async function reload(): Promise<void> {
  message.value = "";
  try {
    analysis.value = await call(client.GET("/api/cards/{card_id}/analysis", { params: cardPath() }));
  } catch (e) {
    analysis.value = null;
    if (!(e instanceof ApiError && e.status === 404)) message.value = errorMessage(e);
  }
  prepared.value = await call(client.GET("/api/cards/{card_id}/prepared", { params: cardPath() }));
  if (view.value && !prepared.value.some((p) => key(p) === view.value)) view.value = "";
  await show();
}

const key = (p: PreparedEntry) => `${p.player_key}/${String(p.greeting)}`;

/** The card alone, as a session state the tabs can show: step 2's parts empty. */
function stepOne(a: CardAnalysisView): SessionState {
  const later = { status: "pending" as const, detail: "made per player: Prepare for one", seconds: null };
  return {
    card_id: props.card.card_id,
    card_name: props.card.name,
    source_file: props.card.source_file,
    run_id: "",
    player: toProfile({}),
    greeting: 0,
    stages: {
      parse: { status: "done", detail: "", seconds: null },
      analyze: { status: "cached", detail: "", seconds: null },
      characters: { status: "cached", detail: "", seconds: null },
      player: later,
      director: later,
      validate: later,
    },
    analysis: a.analysis,
    characters: a.characters,
    player_integration: null,
    threads: [],
    scene: null,
    arc: null,
    events: [],
    validation_warnings: [],
    trace: a.trace,
    error: null,
  };
}

async function show(): Promise<void> {
  const v = view.value;
  if (!v) {
    state.value = analysis.value ? stepOne(analysis.value) : null;
    return;
  }
  const [playerKey = "", g = "0"] = v.split("/");
  state.value = await call(
    client.GET("/api/cards/{card_id}/prepared/{player_key}/{greeting}", {
      params: { path: { card_id: props.card.card_id, player_key: playerKey, greeting: Number(g) } },
    }),
  );
}

watch(
  () => props.card.card_id,
  () => {
    view.value = "";
    job.value = null;
    greeting.value = 0;
    void reload().catch((e: unknown) => (message.value = errorMessage(e)));
  },
  { immediate: true },
);
watch(view, () => void show().catch((e: unknown) => (message.value = errorMessage(e))));
watch(
  () => library.players,
  (players) => {
    if (!players.some((p) => p.slug === playerSlug.value)) playerSlug.value = players[0]?.slug ?? "";
  },
  { immediate: true },
);

const running = computed(() => !!job.value && !job.value.done);

async function prepare(): Promise<void> {
  if (!playerSlug.value || running.value) return;
  message.value = "";
  try {
    const started = await call(
      client.POST("/api/prepare", {
        body: {
          card_id: props.card.card_id,
          player: playerSlug.value,
          greeting: greeting.value,
          force_refresh: false,
        },
      }),
    );
    const done = await followJob(
      started.job_id,
      (j) => (job.value = j),
      () => left,
    );
    if (left || !done) return;
    const s = done.states[0];
    if (done.cancelled) message.value = "Cancelled.";
    else if (s?.error) message.value = `Preparing failed: ${s.error}`;
    await reload();
    const made = prepared.value.find(
      (p) => p.greeting === greeting.value && p.player_name === s?.player.name && p.ok,
    );
    if (made && !s?.error) view.value = key(made);
  } catch (e) {
    message.value = errorMessage(e);
  }
}

async function cancel(): Promise<void> {
  if (job.value) await cancelJob(job.value.job_id).catch((e: unknown) => (message.value = errorMessage(e)));
}

const viewLabel = (p: PreparedEntry) =>
  `${p.player_name} · opening ${String(p.greeting + 1)}${p.ok ? "" : " (failed)"}`;
</script>

<template>
  <div class="analysis-bar">
    <label class="inline"
      >Showing
      <select v-model="view">
        <option value="">Step 1: the card alone</option>
        <option v-for="p in prepared" :key="key(p)" :value="key(p)">Step 2: {{ viewLabel(p) }}</option>
      </select>
    </label>
    <span class="sep"></span>
    <label class="inline"
      >Prepare for
      <select v-model="playerSlug" :disabled="running">
        <option v-for="p in library.players" :key="p.slug" :value="p.slug">{{ p.profile.name }}</option>
      </select>
    </label>
    <label class="inline"
      >opening
      <select v-model.number="greeting" :disabled="running">
        <option v-for="i in card.greetings" :key="i" :value="i - 1">{{ i }}</option>
      </select>
    </label>
    <button type="button" class="auto" :disabled="!playerSlug || running" @click="prepare">Prepare</button>
    <button v-if="running" type="button" class="secondary" @click="cancel">✕ Cancel</button>
    <StageDots v-if="job" :state="job.states[0] ?? null" />
  </div>
  <div v-if="message" class="error-box">{{ message }}</div>
  <div v-if="!state" class="empty">
    Not analysed yet. Prepare it for a player (or start a game with it): step 1 is then kept for every player.
  </div>
  <template v-else>
    <nav class="tabs subtabs">
      <button
        v-for="[k, label] in TABS"
        :key="k"
        type="button"
        :class="{ active: tab === k }"
        @click="tab = k"
      >
        {{ label }}
      </button>
    </nav>
    <div v-if="state.error" class="error-box"><b>Error:</b> {{ state.error }}</div>
    <component :is="tabComponent" :key="view" :state="state" />
  </template>
</template>
