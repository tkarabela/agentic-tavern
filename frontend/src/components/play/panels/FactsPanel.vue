<script setup lang="ts">
// TASK-056: the fact store, fetched from the engine's views when the tab opens and again whenever the log changes
// (the record lane writes it after a turn, while the game is not busy).
import { ref, watch } from "vue";

import { call, client, errorMessage } from "@/api/client";
import type { GameFacts } from "@/api/types";
import { useGameStore } from "@/stores/game";

import FactsView from "./FactsView.vue";

const game = useGameStore();
const facts = ref<GameFacts | null>(null);
const error = ref<string | null>(null);
let latest = 0; // the newest request: an older answer that arrives later is dropped

async function load(): Promise<void> {
  const gameId = game.id;
  if (!gameId) return;
  const request = ++latest;
  try {
    const got = await call(
      client.GET("/api/games/{game_id}/facts", { params: { path: { game_id: gameId } } }),
    );
    if (request === latest) [facts.value, error.value] = [got, null];
  } catch (e) {
    if (request === latest) error.value = errorMessage(e);
  }
}

watch(
  [
    () => game.id,
    () => game.world?.facts.length,
    () => game.world?.refused_facts.length,
    () => game.world?.ledger.length,
    () => game.busy,
  ],
  () => void load(),
  { immediate: true },
);
</script>

<template>
  <div v-if="error" class="error-box">{{ error }}</div>
  <div v-else-if="!facts" class="muted">loading…</div>
  <FactsView v-else :facts="facts" />
</template>
