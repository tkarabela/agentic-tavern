<script setup lang="ts">
// One pipeline step in the chat: a one-line summary; opened, its record and LLM calls (rendered only when open).
// The calls (prompts included, the bulk of a game) are fetched when the row opens, and again if the step changes.
import { ref, watch } from "vue";

import { call, client, errorMessage } from "@/api/client";
import type { LLMCall, StepView } from "@/api/types";
import LlmCall from "@/components/common/LlmCall.vue";
import { useGameStore } from "@/stores/game";

import StepData from "./StepData.vue";

const props = defineProps<{ step: StepView; entryId: number }>();
const game = useGameStore();
const open = ref(false);
const calls = ref<LLMCall[] | null>(null);
const callsError = ref<string | null>(null);
let latest = 0; // the newest request: an older answer that arrives later is dropped

async function loadCalls(): Promise<void> {
  const gameId = game.id;
  if (!open.value || !props.step.call_count || !gameId) return;
  const request = ++latest;
  try {
    const got = await call(
      client.GET("/api/games/{game_id}/entries/{entry_id}/calls", {
        params: { path: { game_id: gameId, entry_id: props.entryId } },
      }),
    );
    if (request === latest) [calls.value, callsError.value] = [got, null];
  } catch (e) {
    if (request === latest) callsError.value = errorMessage(e);
  }
}

watch([open, () => props.step], () => void loadCalls());
</script>

<template>
  <details class="step" :class="step.status" @toggle="open = ($event.target as HTMLDetailsElement).open">
    <summary>
      <span class="dot" :class="step.status">{{ step.title }}</span>
      <span class="step-summary">{{ step.summary }}</span>
      <span class="muted step-time">{{ step.seconds !== null ? `${String(step.seconds)}s` : "…" }}</span>
    </summary>
    <div v-if="open" class="step-body">
      <span v-if="step.status === 'running'" class="muted">running…</span>
      <div v-else-if="step.status === 'error'" class="error-box">{{ step.summary }}</div>
      <template v-else>
        <span v-if="step.status === 'skipped'" class="muted">{{ step.summary }}</span>
        <StepData :data="step.data" />
      </template>
      <template v-if="step.call_count">
        <h4>LLM calls</h4>
        <div v-if="callsError" class="error-box">{{ callsError }}</div>
        <span v-else-if="!calls" class="muted">loading…</span>
        <LlmCall v-for="(c, i) in calls ?? []" :key="i" :call="c" />
      </template>
    </div>
  </details>
</template>
