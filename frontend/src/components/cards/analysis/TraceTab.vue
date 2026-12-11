<script setup lang="ts">
import { computed } from "vue";

import type { SessionState } from "@/api/types";
import LlmCall from "@/components/common/LlmCall.vue";

const props = defineProps<{ state: SessionState }>();

const totals = computed(() =>
  props.state.trace.reduce(
    (a, t) => ({
      prompt: a.prompt + (t.prompt_tokens ?? 0),
      completion: a.completion + (t.completion_tokens ?? 0),
      reasoning: a.reasoning + (t.reasoning_tokens ?? 0),
      latency: a.latency + t.latency_s,
    }),
    { prompt: 0, completion: 0, reasoning: 0, latency: 0 },
  ),
);
</script>

<template>
  <div v-if="!state.trace.length" class="empty">No LLM calls yet.</div>
  <template v-else>
    <p class="muted">
      {{ state.trace.length }} calls · {{ totals.prompt.toLocaleString() }} prompt +
      {{ totals.completion.toLocaleString() }} completion tokens<template v-if="totals.reasoning">
        (of which {{ totals.reasoning.toLocaleString() }} reasoning)</template
      >
      · {{ totals.latency.toFixed(1) }} s summed latency (cached calls included)
    </p>
    <LlmCall v-for="(t, i) in state.trace" :key="i" :call="t" />
  </template>
</template>
