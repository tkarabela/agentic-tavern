<script setup lang="ts">
// TASK-022: what each NPC has asked for, demanded or offered, and what came of it (shown to its actor and the
// director so a settled point is not put again).
import type { StepOf } from "@/api/types";
import KvRow from "@/components/common/KvRow.vue";
import PlainList from "@/components/common/PlainList.vue";

defineProps<{ data: StepOf<"asks"> }>();

type Item = StepOf<"asks">["asks"][string][number];

function line(a: Item): string {
  const again = a.times_since ? `, put ${String(a.times_since)} more times` : "";
  return `${a.what} (first put at T${String(a.first_turn)}${again}) — ${a.status}${a.outcome ? `: ${a.outcome}` : ""}`;
}
</script>

<template>
  <dl class="kv">
    <KvRow
      label="Built from"
      :text="
        data.since < 0
          ? `turns up to T${String(data.upto)}`
          : `the lists at T${String(data.since)} and turns T${String(data.since + 1)} to T${String(data.upto)}`
      "
    />
    <KvRow v-for="(items, cid) in data.asks" :key="cid" :label="String(cid)"
      ><PlainList :items="items.map(line)"
    /></KvRow>
    <KvRow v-if="!Object.keys(data.asks).length && !data.error" label="Points" text="(none)" />
    <KvRow v-if="data.dropped_ids.length" label="Unknown ids" :text="data.dropped_ids.join(', ')" />
    <KvRow v-if="data.error" label="Error"
      ><span class="warn">{{ data.error }}</span></KvRow
    >
  </dl>
</template>
