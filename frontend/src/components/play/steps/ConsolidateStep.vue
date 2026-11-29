<script setup lang="ts">
// TASK-055: one character's memories of a closed scene, from the record lane: the events it was given, the memories
// kept, and those the checks dropped, with why.
import type { StepOf } from "@/api/types";
import KvRow from "@/components/common/KvRow.vue";
import PlainList from "@/components/common/PlainList.vue";

defineProps<{ data: StepOf<"consolidate"> }>();
</script>

<template>
  <dl class="kv">
    <KvRow label="Scene" :text="`${String(data.scene + 1)} · events ${data.events.join(', ') || '(none)'}`" />
    <KvRow label="Memories"
      ><PlainList
        :items="
          data.memories.map((m) => `${m.text} (${String(m.importance)}/10; ${m.source_event_ids.join(', ')})`)
        "
    /></KvRow>
    <KvRow v-if="data.dropped.length" label="Dropped"
      ><PlainList :items="data.dropped.map((d) => `${d.text} — ${d.reasons.join('; ')}`)"
    /></KvRow>
    <KvRow v-if="data.error" label="Error"
      ><span class="warn">{{ data.error }}</span></KvRow
    >
  </dl>
</template>
