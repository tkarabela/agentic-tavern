<script setup lang="ts">
// TASK-050: the game's token usage, per stage and per model, from every attempt of its steps (failed ones too: a
// provider bills them). Fetched when the panel opens and again each time a turn ends.
import { computed, ref, watch } from "vue";

import { call, client, errorMessage } from "@/api/client";
import type { GameUsage } from "@/api/types";
import { useGameStore } from "@/stores/game";

const game = useGameStore();
const usage = ref<GameUsage | null>(null);
const error = ref<string | null>(null);
let latest = 0; // the newest request: an older answer that arrives later is dropped

async function load(): Promise<void> {
  const gameId = game.id;
  if (!gameId || game.busy) return;
  const request = ++latest;
  try {
    const got = await call(
      client.GET("/api/games/{game_id}/usage", { params: { path: { game_id: gameId } } }),
    );
    if (request === latest) [usage.value, error.value] = [got, null];
  } catch (e) {
    if (request === latest) error.value = errorMessage(e);
  }
}

// a turn streams many changes while busy; count once it is over (and after an undo or a swipe, which are not busy)
watch([() => game.id, () => game.entries.at(-1)?.seq, () => game.busy], () => void load(), {
  immediate: true,
});

const num = (n: number): string => n.toLocaleString();
// "model @ host": the host on a line of its own, the narrow column's widest part
const split = (key: string): [string, string] => {
  const at = key.lastIndexOf(" @ ");
  return at < 0 ? [key, ""] : [key.slice(0, at), key.slice(at + 3)];
};
const tables = computed(() =>
  usage.value
    ? [
        { title: "Per stage", head: "Stage", other: "on", rows: usage.value.stages },
        { title: "Per model", head: "Model", other: "for", rows: usage.value.models },
      ]
    : [],
);
</script>

<template>
  <div v-if="error" class="error-box">{{ error }}</div>
  <div v-else-if="!usage" class="muted">loading…</div>
  <div v-else-if="!usage.total.calls" class="muted">No LLM calls yet.</div>
  <div v-else class="usage">
    <p class="muted">
      {{ num(usage.total.calls) }} calls ({{ num(usage.total.failed) }} not used) ·
      {{ num(usage.total.prompt_tokens) }} prompt tokens ({{ num(usage.total.cached_tokens) }} cached) ·
      {{ num(usage.total.completion_tokens) }} completion tokens ({{
        num(usage.total.reasoning_tokens)
      }}
      reasoning) · {{ usage.total.latency_s.toFixed(1) }} s of calls
      <template v-if="usage.total.unreported"> · {{ usage.total.unreported }} without counts</template>
      <template v-if="usage.replayed">
        · {{ usage.replayed }} replayed from the game this one was forked from, not counted</template
      >
    </p>
    <template v-for="t in tables" :key="t.title">
      <h4>{{ t.title }}</h4>
      <table>
        <tr>
          <th>{{ t.head }}</th>
          <th class="n">Calls</th>
          <th class="n" title="prompt tokens, and below them the part served from the provider's cache">
            Prompt<span class="sub">cached</span>
          </th>
          <th class="n" title="completion tokens, and below them the part spent reasoning">
            Completion<span class="sub">reasoning</span>
          </th>
          <th class="n">Time</th>
        </tr>
        <tr v-for="r in t.rows" :key="r.key">
          <td class="name">
            <code>{{ split(r.key)[0] }}</code>
            <span v-if="split(r.key)[1]" class="sub">{{ split(r.key)[1] }}</span>
            <span class="sub">{{ t.other }} {{ r.models.map((m) => split(m)[0]).join(", ") }}</span>
          </td>
          <td class="n" :title="r.failed ? `${String(r.failed)} not used (retried or failed)` : ''">
            {{ num(r.calls) }}<span v-if="r.failed" class="sub">{{ r.failed }} not used</span>
          </td>
          <td class="n">
            {{ num(r.prompt_tokens) }}<span class="sub">{{ num(r.cached_tokens) }}</span>
          </td>
          <td class="n" :title="r.reasoning_estimated ? 'reasoning partly estimated from its text' : ''">
            {{ num(r.completion_tokens)
            }}<span class="sub">{{ r.reasoning_estimated ? "~" : "" }}{{ num(r.reasoning_tokens) }}</span>
          </td>
          <td class="n">{{ r.latency_s.toFixed(1) }} s</td>
        </tr>
      </table>
    </template>
  </div>
</template>

<style scoped>
.n {
  text-align: right;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}
.usage {
  overflow-x: auto;
}
.sub {
  display: block;
  color: var(--muted);
  font-size: 11px;
  font-weight: normal;
}
.name {
  overflow-wrap: anywhere;
}
h4 {
  margin: 12px 0 4px;
}
</style>
