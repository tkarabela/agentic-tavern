<script setup lang="ts">
// TASK-104.1: what ingestion made of a card: step 1 (the card alone: its analysis and characters), and step 2 for a
// player and an opening (the player's integration, the director's threads, opening scene and arc). Each is cached;
// Prepare runs what is missing, and can be cancelled. TASK-117.3: Edit turns the tabs into forms of the step shown,
// saved when ingestion's checks take it; Discard edits goes back to what ingestion made.
import { type Component, computed, onBeforeUnmount, ref, watch } from "vue";

import { ApiError, call, client, errorMessage } from "@/api/client";
import type { CardAnalysisView, CardSummary, JobStatus, PreparedEntry, SessionState } from "@/api/types";
import StageDots from "@/components/common/StageDots.vue";
import { EDITED, type EditTarget } from "@/lib/analysisEdit";
import { cancelJob, followJob } from "@/lib/jobs";
import { toProfile } from "@/lib/player";
import { useAnalysisEditStore } from "@/stores/analysisEdit";
import { useLibraryStore } from "@/stores/library";

import ArcTab from "./analysis/ArcTab.vue";
import CastTab from "./analysis/CastTab.vue";
import ArcEdit from "./analysis/edit/ArcEdit.vue";
import CastEdit from "./analysis/edit/CastEdit.vue";
import EventsEdit from "./analysis/edit/EventsEdit.vue";
import JsonEdit from "./analysis/edit/JsonEdit.vue";
import OverviewEdit from "./analysis/edit/OverviewEdit.vue";
import PlayerEdit from "./analysis/edit/PlayerEdit.vue";
import EventsTab from "./analysis/EventsTab.vue";
import JsonTab from "./analysis/JsonTab.vue";
import OverviewTab from "./analysis/OverviewTab.vue";
import PlayerTab from "./analysis/PlayerTab.vue";
import TraceTab from "./analysis/TraceTab.vue";

const props = defineProps<{ card: CardSummary }>();
const library = useLibraryStore();
const edit = useAnalysisEditStore();

// each tab: its view, and its form while editing (null: shown as it is), per step
const TABS = [
  ["overview", "Overview", OverviewTab, { 1: OverviewEdit, 2: OverviewEdit }],
  ["cast", "Cast", CastTab, { 1: CastEdit, 2: null }],
  ["player", "Player", PlayerTab, { 1: null, 2: PlayerEdit }],
  ["arc", "Director arc", ArcTab, { 1: null, 2: ArcEdit }],
  ["events", "Events", EventsTab, { 1: null, 2: EventsEdit }],
  ["trace", "Trace", TraceTab, { 1: null, 2: null }],
  ["json", "JSON", JsonTab, { 1: JsonEdit, 2: JsonEdit }],
] as const satisfies readonly (readonly [string, string, Component, Record<1 | 2, Component | null>])[];
type Tab = (typeof TABS)[number][0];
const tab = ref<Tab>("overview");

const analysis = ref<CardAnalysisView | null>(null);
const prepared = ref<PreparedEntry[]>([]);
const view = ref(""); // "" step 1 only; else "<player_key>/<greeting>"
const state = ref<SessionState | null>(null);
const message = ref("");
const playerSlug = ref("");
const greeting = ref(0);
const job = ref<JobStatus | null>(null);
let left = false;
onBeforeUnmount(() => {
  left = true;
  edit.cancel();
});

const cardPath = () => ({ path: { card_id: props.card.card_id } });

async function reload(): Promise<void> {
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
  const step1 = {
    status: "cached" as const,
    detail: a.edited && !a.edited.problem ? EDITED : "",
    seconds: null,
  };
  return {
    card_id: props.card.card_id,
    card_name: props.card.name,
    source_file: props.card.source_file,
    run_id: "",
    player: toProfile({}),
    greeting: 0,
    stages: {
      parse: { status: "done", detail: "", seconds: null },
      analyze: step1,
      characters: { ...step1 },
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
    edit.cancel();
    view.value = "";
    job.value = null;
    greeting.value = 0;
    message.value = "";
    void reload().catch((e: unknown) => (message.value = errorMessage(e)));
  },
  { immediate: true },
);
watch(view, () => {
  edit.cancel();
  message.value = "";
  void show().catch((e: unknown) => (message.value = errorMessage(e)));
});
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
  `${p.player_name} · opening ${String(p.greeting + 1)}${p.ok ? "" : " (failed)"}${p.edited ? " · edited" : ""}`;

// --- TASK-117.3: editing --------------------------------------------------------------------------------------------

const entry = computed(() => prepared.value.find((p) => key(p) === view.value) ?? null);
const target = computed<EditTarget | null>(() => {
  if (!view.value) return analysis.value ? { step: 1 } : null;
  const e = entry.value;
  return e?.ok && state.value?.arc ? { step: 2, playerKey: e.player_key, greeting: e.greeting } : null;
});
const editing = computed(() => edit.draft !== null && edit.cardId === props.card.card_id);
const shown = computed(() => (editing.value ? edit.draft : state.value));
const isEdited = computed(() =>
  view.value ? !!entry.value?.edited : !!analysis.value?.edited && !analysis.value.edited.problem,
);
const tabView = computed(() => {
  const t = TABS.find(([k]) => k === tab.value) ?? TABS[0];
  const form = editing.value ? t[3][edit.step] : null;
  return { component: form ?? t[2], form: !!form };
});

function startEdit(): void {
  if (!target.value || !state.value) return;
  message.value = "";
  edit.start(props.card.card_id, target.value, state.value);
}

async function save(): Promise<void> {
  const step = edit.step;
  const saved = await edit.save();
  if (!saved) return;
  message.value =
    step === 1 && saved.removed
      ? `Saved. ${String(saved.removed)} preparation${saved.removed === 1 ? "" : "s"} made from the old analysis ` +
        "removed: Prepare makes them again from this one."
      : "Saved.";
  await reload();
}

const armed = ref(false);
async function discard(): Promise<void> {
  if (!target.value) return;
  if (!armed.value) {
    armed.value = true;
    setTimeout(() => (armed.value = false), 3000);
    return;
  }
  armed.value = false;
  try {
    const r = await edit.discard(props.card.card_id, target.value);
    message.value = r.prepared_removed
      ? `Edits discarded, with the ${String(r.prepared_removed)} preparation${r.prepared_removed === 1 ? "" : "s"} made from them.`
      : "Edits discarded.";
    await reload();
  } catch (e) {
    message.value = errorMessage(e);
  }
}
</script>

<template>
  <div class="analysis-bar">
    <label class="inline"
      >Showing
      <select v-model="view" :disabled="editing">
        <option value="">
          Step 1: the card alone{{ analysis?.edited && !analysis.edited.problem ? " · edited" : "" }}
        </option>
        <option v-for="p in prepared" :key="key(p)" :value="key(p)">Step 2: {{ viewLabel(p) }}</option>
      </select>
    </label>
    <StageDots v-if="state && !job" :state="state" />
    <span v-if="isEdited" class="chip edited" title="Edited on the card screen">✎ edited</span>
    <template v-if="!editing">
      <button type="button" class="secondary" :disabled="!target || running" @click="startEdit">
        ✎ Edit
      </button>
      <button
        v-if="isEdited"
        type="button"
        class="secondary"
        :title="view ? 'Go back to this preparation as made' : 'Go back to the analysis as ingestion made it'"
        @click="discard"
      >
        {{ armed ? "Confirm discard?" : "Discard edits" }}
      </button>
    </template>
    <span class="sep"></span>
    <label class="inline"
      >Prepare for
      <select v-model="playerSlug" :disabled="running || editing">
        <option v-for="p in library.players" :key="p.slug" :value="p.slug">{{ p.profile.name }}</option>
      </select>
    </label>
    <label class="inline"
      >opening
      <select v-model.number="greeting" :disabled="running || editing">
        <option v-for="i in card.greetings" :key="i" :value="i - 1">{{ i }}</option>
      </select>
    </label>
    <button type="button" class="auto" :disabled="!playerSlug || running || editing" @click="prepare">
      Prepare
    </button>
    <button v-if="running" type="button" class="secondary" @click="cancel">✕ Cancel</button>
    <StageDots v-if="job" :state="job.states[0] ?? null" />
  </div>

  <div v-if="editing" class="analysis-bar edit-bar">
    <button
      type="button"
      class="auto"
      :disabled="!edit.dirty || edit.saving || !!edit.jsonError"
      @click="save"
    >
      {{ edit.saving ? "Saving…" : "Save" }}
    </button>
    <button type="button" class="secondary" :disabled="edit.saving" @click="edit.cancel()">Cancel</button>
    <span v-if="edit.step === 1" class="hint">
      Editing step 1, the card alone.
      <template v-if="prepared.length">
        Saving removes the {{ prepared.length }} preparation{{ prepared.length === 1 ? "" : "s" }} made from
        it (Prepare makes them again).
      </template>
      An edit of the card itself (the Card tab) gives it a new analysis, without these edits.
    </span>
    <span v-else class="hint">
      Editing step 2 for {{ entry?.player_name }}, opening {{ (entry?.greeting ?? 0) + 1 }}: kept until step 1
      changes.
    </span>
  </div>
  <div v-if="editing && edit.jsonError" class="error-box">{{ edit.jsonError }}</div>
  <div v-if="editing && edit.problems.length" class="error-box problems">
    <b>Not saved:</b>
    <ul class="plain">
      <li v-for="(p, i) in edit.problems" :key="i">{{ p }}</li>
    </ul>
  </div>
  <div v-if="message" class="error-box">{{ message }}</div>
  <div v-if="!view && analysis?.edited?.problem" class="error-box">
    <b>The edited analysis is not used:</b> it no longer reads ({{ analysis.edited.problem }}). Ingestion's
    analysis is shown; Discard edits drops it.
  </div>
  <div v-if="!view && !editing && analysis?.warnings.length" class="warn">
    Ingestion's checks find: {{ analysis.warnings.join(" ") }}
  </div>
  <div v-if="!shown" class="empty">
    Not analysed yet. Prepare it for a player (or start a game with it): step 1 is then kept for every player.
  </div>
  <template v-else>
    <nav class="tabs subtabs">
      <button
        v-for="t in TABS"
        :key="t[0]"
        type="button"
        :class="{ active: tab === t[0] }"
        @click="tab = t[0]"
      >
        {{ t[1] }}<template v-if="editing && t[3][edit.step]"> ✎</template>
      </button>
    </nav>
    <div v-if="shown.error" class="error-box"><b>Error:</b> {{ shown.error }}</div>
    <p v-if="editing && !tabView.form" class="hint">
      Not edited here in step {{ edit.step }}: the tabs marked ✎ edit it, and the JSON tab every field.
    </p>
    <component :is="tabView.component" v-if="tabView.form" :key="`edit:${view}`" />
    <component :is="tabView.component" v-else :key="view" :state="shown" />
  </template>
</template>
