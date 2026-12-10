<script setup lang="ts">
// One LLM call, as a Trace row: prompt messages, reasoning, raw response, latency and token counts (in, out, and the
// reasoning within out; "~" when the count was estimated from the reasoning's text: the server reported none).
import { computed } from "vue";

import type { LLMCall } from "@/api/types";

const props = defineProps<{ call: LLMCall }>();

// messages are OpenAI chat messages; content is a string here, but render anything else as JSON
const text = (v: unknown): string => (typeof v === "string" ? v : v == null ? "" : JSON.stringify(v));
const messages = computed(() =>
  props.call.messages.map((m) => ({ role: text(m.role), content: text(m.content) })),
);
const hasParams = computed(() => Object.keys(props.call.params).length > 0);
</script>

<template>
  <details class="trace-row box" :class="{ fail: !call.ok && !call.pending, cached: call.cached }">
    <summary>
      <b>{{ call.stage }}</b> · {{ call.label }} · attempt {{ call.attempt }} ·
      {{ call.pending ? "running" : call.ok ? "ok" : "FAILED" }}
      <template v-if="call.context_warning"> · ⚠ prompt cut</template>
      <template v-if="!call.pending">
        · {{ call.latency_s }}s · {{ call.prompt_tokens ?? "?" }} in
        <template v-if="call.cached_tokens">({{ call.cached_tokens }} cached)</template>
        / {{ call.completion_tokens ?? "?" }} out tok
        <template v-if="call.reasoning_tokens">
          ({{ call.reasoning_estimated ? "~" : "" }}{{ call.reasoning_tokens }} reasoning)
        </template>
      </template>
      <template v-if="call.cached"> · cached</template>
      {{ " " }}
      <span v-if="call.model" class="chip" :class="`role-${call.role}`">
        {{ call.role ? `${call.role}: ` : "" }}{{ call.model }}{{ call.mode ? ` · ${call.mode}` : "" }}
      </span>
    </summary>
    <div v-if="call.error" class="error-box">{{ call.error }}</div>
    <div v-if="call.context_warning" class="warn">⚠ {{ call.context_warning }}</div>
    <div v-if="hasParams" class="muted">
      params: <code>{{ JSON.stringify(call.params) }}</code>
    </div>
    <details v-for="(m, j) in messages" :key="j">
      <summary>{{ m.role }} message ({{ m.content.length.toLocaleString() }} chars)</summary>
      <pre>{{ m.content }}</pre>
    </details>
    <details v-if="call.reasoning">
      <summary>reasoning ({{ call.reasoning.length.toLocaleString() }} chars)</summary>
      <pre>{{ call.reasoning }}</pre>
    </details>
    <details open>
      <summary>raw response</summary>
      <pre>{{ call.raw_response }}</pre>
    </details>
  </details>
</template>
