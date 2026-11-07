<script setup lang="ts">
import { ref, watch } from "vue";

import { errorMessage } from "@/api/client";
import { useInspectorStore } from "@/stores/inspector";

const store = useInspectorStore();
const chosen = ref("");

// follow the loaded run (a chosen player loads their latest run)
watch(
  () => store.runId,
  (id) => (chosen.value = id ?? ""),
);

function load(): void {
  store.loadRun(chosen.value).catch((e: unknown) => (store.status = errorMessage(e)));
}
</script>

<template>
  <section class="panel">
    <h2>Past runs</h2>
    <div class="row2">
      <select v-model="chosen">
        <option value="">— select a run —</option>
        <option v-for="r in store.runs" :key="r.run_id" :value="r.run_id">
          {{ r.run_id }} · {{ r.player_name }} · {{ r.cards }} cards
        </option>
      </select>
      <button type="button" class="secondary" @click="load">Load</button>
    </div>
  </section>
</template>
