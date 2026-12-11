<script setup lang="ts">
// TASK-104.6: a new game: a card, a saved player, the opening and the mode. A staged game is prepared first
// (ingestion's two steps, each taken from its cache when done before), which can be cancelled; then it opens.
import { computed, onBeforeUnmount, ref, watch } from "vue";
import { useRouter } from "vue-router";

import { call, client, errorMessage } from "@/api/client";
import type { CardDetail, JobStatus } from "@/api/types";
import StageDots from "@/components/common/StageDots.vue";
import { cancelJob, followJob } from "@/lib/jobs";
import { playRoute } from "@/router";
import { avatarUrl, portraitUrl, useLibraryStore } from "@/stores/library";
import { useModelsStore } from "@/stores/models";

const props = defineProps<{ cardId?: string }>();
const library = useLibraryStore();
const router = useRouter();

const cardId = ref(props.cardId ?? "");
const playerSlug = ref("");
const greeting = ref(0);
const mode = ref<"staged" | "chat">("staged");
const force = ref(false);
const detail = ref<CardDetail | null>(null);
const job = ref<JobStatus | null>(null);
const working = ref(false);
const error = ref("");
let left = false;
onBeforeUnmount(() => (left = true));

watch(
  () => props.cardId,
  (id) => {
    if (id) cardId.value = id;
  },
);
watch(
  () => [library.cards, library.players] as const,
  ([cards, players]) => {
    if (!cardId.value || !cards.some((c) => c.card_id === cardId.value))
      cardId.value = cards[0]?.card_id ?? "";
    if (!players.some((p) => p.slug === playerSlug.value)) playerSlug.value = players[0]?.slug ?? "";
  },
  { immediate: true },
);
watch(
  cardId,
  async (id) => {
    detail.value = null;
    greeting.value = 0;
    if (!id) return;
    try {
      const d = await call(client.GET("/api/cards/{card_id}", { params: { path: { card_id: id } } }));
      if (cardId.value === id) detail.value = d;
    } catch (e) {
      error.value = errorMessage(e);
    }
  },
  { immediate: true },
);

const player = computed(() => library.players.find((p) => p.slug === playerSlug.value));
const card = computed(() => library.cards.find((c) => c.card_id === cardId.value));
const cardImage = computed(() => (card.value?.avatar ? avatarUrl(card.value.card_id) : null));
const playerImage = computed(() =>
  player.value?.portrait ? portraitUrl(player.value.slug, Math.round(player.value.updated)) : null,
);
const initial = (name: string | undefined) => (name ?? "?").trim().charAt(0).toUpperCase() || "?";
const openings = computed(() => {
  const d = detail.value;
  if (!d) return [];
  const name = player.value?.profile.name ?? "you";
  return [d.first_mes, ...d.alternate_greetings].map((t) =>
    t
      .replace(/\{\{char\}\}/gi, d.name)
      .replace(/\{\{user\}\}/gi, name)
      .replace(/\s+/g, " ")
      .trim(),
  );
});
const snippet = (t: string, max = 80) => (t.length > max ? `${t.slice(0, max)}…` : t);
const ready = computed(() => !!cardId.value && !!playerSlug.value && !working.value);

async function startGame(): Promise<void> {
  const { game_id } = await call(
    client.POST("/api/games", {
      body: {
        run_id: "",
        card_id: cardId.value,
        player: playerSlug.value,
        greeting: greeting.value,
        mode: mode.value,
      },
    }),
  );
  await router.push(playRoute(game_id));
}

async function start(): Promise<void> {
  if (!ready.value) return;
  working.value = true;
  error.value = "";
  job.value = null;
  try {
    if (mode.value === "chat") {
      await startGame();
      return;
    }
    const started = await call(
      client.POST("/api/prepare", {
        body: {
          card_id: cardId.value,
          player: playerSlug.value,
          greeting: greeting.value,
          force_refresh: force.value,
        },
      }),
    );
    const done = await followJob(
      started.job_id,
      (j) => (job.value = j),
      () => left,
    );
    if (left || !done) return;
    const state = done.states[0];
    if (done.cancelled) {
      error.value = "Cancelled.";
    } else if (done.error || state?.error) {
      error.value = `Preparing failed: ${state?.error ?? done.error ?? ""}`;
      void useModelsStore().check(true);
    } else {
      await startGame();
    }
  } catch (e) {
    error.value = errorMessage(e);
    void useModelsStore().check(true);
  } finally {
    working.value = false;
  }
}

async function cancel(): Promise<void> {
  if (!job.value) return;
  try {
    await cancelJob(job.value.job_id);
  } catch (e) {
    error.value = errorMessage(e);
  }
}

const preparing = computed(() => (working.value && job.value && !job.value.done ? job.value : null));
const cachedNote = computed(() => {
  const s = job.value?.states[0];
  if (!s) return "";
  const cached = Object.values(s.stages).filter((st) => st.status === "cached").length;
  return cached ? `${String(cached)} stage(s) taken from the cache` : "";
});
</script>

<template>
  <section class="panel new-game">
    <h2>New game</h2>
    <div v-if="!library.players.length" class="warn">
      No saved player yet: <RouterLink :to="{ name: 'players' }">make one</RouterLink> first.
    </div>
    <div class="new-game-grid">
      <div class="pick">
        <img v-if="cardImage" class="pick-image card-pic" :src="cardImage" alt="" />
        <div v-else class="pick-image card-pic empty">{{ initial(card?.name) }}</div>
        <div class="pick-fields">
          <label
            >Card
            <select v-model="cardId" class="card-select" :disabled="working">
              <option v-for="c in library.cards" :key="c.card_id" :value="c.card_id">{{ c.name }}</option>
            </select>
          </label>
          <label
            >Opening
            <select
              v-model.number="greeting"
              class="opening-select"
              :disabled="working || openings.length < 2"
            >
              <option v-for="(t, i) in openings" :key="i" :value="i">
                {{ i + 1 }}{{ i === 0 ? " (first message)" : "" }} — {{ snippet(t) }}
              </option>
            </select>
          </label>
        </div>
      </div>
      <div class="pick">
        <img v-if="playerImage" class="pick-image player-pic" :src="playerImage" alt="" />
        <div v-else class="pick-image player-pic empty">{{ initial(player?.profile.name) }}</div>
        <div class="pick-fields">
          <label
            >Player
            <select v-model="playerSlug" class="player-select" :disabled="working">
              <option v-for="p in library.players" :key="p.slug" :value="p.slug">{{ p.profile.name }}</option>
            </select>
          </label>
          <label
            >Mode
            <select v-model="mode" class="mode-select" :disabled="working">
              <option value="staged">Staged (the engine's stages; prepared first)</option>
              <option value="chat">Chat (the card's own text, one writer call a turn)</option>
            </select>
          </label>
        </div>
      </div>
    </div>
    <div class="new-game-actions">
      <label
        v-if="mode === 'staged'"
        class="check"
        title="Run both ingestion steps again, ignoring the caches"
      >
        <input v-model="force" type="checkbox" :disabled="working" /> Prepare again
      </label>
      <button type="button" class="start-btn" :disabled="!ready" @click="start">▶ Start</button>
      <button v-if="preparing" type="button" class="secondary" @click="cancel">✕ Cancel</button>
    </div>
    <div v-if="job" class="prepare-progress">
      <StageDots :state="job.states[0] ?? null" />
      <span class="muted">{{ preparing ? "preparing…" : "" }} {{ cachedNote }}</span>
    </div>
    <div v-if="error" class="error-box">{{ error }}</div>
  </section>
</template>
