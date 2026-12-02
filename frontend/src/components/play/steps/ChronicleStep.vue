<script setup lang="ts">
// TASK-056: the chronicler's facts of a turn or a closed scene, from the record lane: the events it was given, the
// facts kept, and those code refused, with why. TASK-072: a closing call (unit 'c3') lists the open facts it asked
// about and those it ended, each with the event that shows it, and the ends its check did not confirm.
import type { StepOf } from "@/api/types";
import KvRow from "@/components/common/KvRow.vue";
import PlainList from "@/components/common/PlainList.vue";

defineProps<{ data: StepOf<"chronicle"> }>();
</script>

<template>
  <dl class="kv">
    <KvRow label="Span" :text="`${data.unit} · events ${data.events.join(', ') || '(none)'}`" />
    <KvRow label="Facts"
      ><PlainList :items="data.facts.map((f) => `${f.text} (${f.kind}; ${f.event_id})`)"
    /></KvRow>
    <KvRow v-if="data.asked?.length" label="Asked" :text="data.asked.join(', ')" />
    <KvRow v-if="data.ended?.length" label="Ended"
      ><PlainList :items="data.ended.map((e) => `${e.fact}: ${e.how} (${e.event})`)"
    /></KvRow>
    <KvRow v-if="data.unconfirmed?.length" label="Not confirmed"
      ><PlainList :items="data.unconfirmed.map((e) => `${e.fact}: ${e.how} (${e.event})`)"
    /></KvRow>
    <KvRow v-if="data.refused.length" label="Refused"
      ><PlainList :items="data.refused.map((r) => `${JSON.stringify(r.raw)} — ${r.reason}`)"
    /></KvRow>
    <KvRow v-if="data.error" label="Error"
      ><span class="warn">{{ data.error }}</span></KvRow
    >
  </dl>
</template>
