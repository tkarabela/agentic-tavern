<script setup lang="ts">
// The ingestion stages of a session, each a dot coloured by its status (running, done, cached, error, skipped);
// TASK-117: a stage edited on the card screen is marked ✎.
import type { SessionState } from "@/api/types";
import { EDITED } from "@/lib/analysisEdit";
import { STAGES, type Stage, stage } from "@/lib/session";

const props = defineProps<{ state: SessionState | null }>();

function dot(name: Stage): { status: string; title: string; edited: boolean } {
  const st = stage(props.state ?? undefined, name);
  const status = st?.status ?? "pending";
  return {
    status,
    title: `${name}: ${status}${st?.detail ? ` — ${st.detail}` : ""}`,
    edited: st?.detail === EDITED,
  };
}
</script>

<template>
  <span class="stages">
    <span
      v-for="name in STAGES"
      :key="name"
      class="dot"
      :class="[dot(name).status, { edited: dot(name).edited }]"
      :title="dot(name).title"
      >{{ dot(name).edited ? `✎ ${name}` : name }}</span
    >
  </span>
</template>
