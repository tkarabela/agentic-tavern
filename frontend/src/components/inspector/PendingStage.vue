<script setup lang="ts">
// Placeholder for a section whose ingestion stage has not produced its output (yet).
import { computed } from "vue";

import type { SessionState } from "@/api/types";
import { type Stage, stage as stageOf } from "@/lib/session";

const props = defineProps<{ state: SessionState; stage: Stage }>();
const st = computed(() => stageOf(props.state, props.stage));
</script>

<template>
  <div class="empty">
    Stage <b>{{ props.stage }}</b
    >: {{ st?.status ?? "pending" }}<template v-if="st?.detail"> — {{ st.detail }}</template>
  </div>
</template>
