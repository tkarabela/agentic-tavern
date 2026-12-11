<script setup lang="ts">
// The ingestion stages of a session, each a dot coloured by its status (running, done, cached, error, skipped).
import type { SessionState } from "@/api/types";
import { STAGES, type Stage, stage } from "@/lib/session";

const props = defineProps<{ state: SessionState | null }>();

function dot(name: Stage): { status: string; title: string } {
  const st = stage(props.state ?? undefined, name);
  const status = st?.status ?? "pending";
  return { status, title: `${name}: ${status}${st?.detail ? ` — ${st.detail}` : ""}` };
}
</script>

<template>
  <span class="stages">
    <span v-for="name in STAGES" :key="name" class="dot" :class="dot(name).status" :title="dot(name).title">{{
      name
    }}</span>
  </span>
</template>
