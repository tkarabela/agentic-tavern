<script setup lang="ts">
// TASK-051: what the director and the adjudicator are told now about this panel's state, from the readout.
import { computed } from "vue";

import { useGameStore } from "@/stores/game";

const props = defineProps<{ keys: readonly string[] }>();
const game = useGameStore();
const sections = computed(() => (game.readout?.briefing ?? []).filter((b) => props.keys.includes(b.key)));
</script>

<template>
  <details v-if="sections.length" class="box briefing">
    <summary class="muted">What the planners are told</summary>
    <template v-for="b in sections" :key="b.key">
      <h4>{{ b.key }}</h4>
      <pre>{{ b.text }}</pre>
    </template>
  </details>
</template>

<style scoped>
.briefing {
  margin-top: 10px;
}
.briefing pre {
  white-space: pre-wrap;
  font-size: 12px;
  margin: 0 0 6px;
}
.briefing h4 {
  margin: 6px 0 2px;
}
</style>
