<script setup lang="ts">
// TASK-048.2: the keeper's pass over the exchanges it read: who was in the scene, and what it added or changed.
import type { StepOf } from "@/api/types";
import KvRow from "@/components/common/KvRow.vue";

defineProps<{ data: StepOf<"keeper"> }>();
</script>

<template>
  <dl class="kv">
    <KvRow label="Read" :text="data.turns.map((t) => `T${String(t)}`).join(', ')" />
    <KvRow label="In the scene" :text="data.present.join(', ') || '(no one)'" />
    <KvRow v-if="data.added.length" label="Added" :text="data.added.join(', ')" />
    <KvRow v-if="data.changed.length" label="Changed" :text="data.changed.join(', ')" />
    <KvRow v-if="data.refused.length" label="Refused"
      ><span class="warn">{{ data.refused.join("; ") }}</span></KvRow
    >
    <KvRow label="Entries" :text="String(data.entries)" />
  </dl>
</template>
