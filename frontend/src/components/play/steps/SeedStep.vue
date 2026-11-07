<script setup lang="ts">
import { computed } from "vue";

import type { StepOf } from "@/api/types";
import KvRow from "@/components/common/KvRow.vue";
import { useGameStore } from "@/stores/game";

const props = defineProps<{ data: StepOf<"seed"> }>();
const game = useGameStore();
const knowledge = computed(() =>
  Object.entries(props.data.knowledge)
    .map(([cid, events]) => `${game.nameOf(cid)}: ${String(events.length)}`)
    .join(" · "),
);
</script>

<template>
  <dl class="kv">
    <KvRow label="Seed events" :text="String(data.events.length)" />
    <KvRow label="Knowledge" :text="knowledge" />
    <KvRow
      v-if="data.models"
      label="Models"
      :text="`planner: ${data.models.planner.model} · writer: ${data.models.writer.model}`"
    />
  </dl>
</template>
