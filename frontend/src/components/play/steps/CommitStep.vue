<script setup lang="ts">
import type { StepOf } from "@/api/types";
import KvRow from "@/components/common/KvRow.vue";
import PlainList from "@/components/common/PlainList.vue";

defineProps<{ data: StepOf<"commit"> }>();
</script>

<template>
  <dl class="kv">
    <KvRow v-if="data.introduced.length" label="Introduced"><PlainList :items="data.introduced" /></KvRow>
    <KvRow label="Ledger"><PlainList :items="data.events" /></KvRow>
    <KvRow label="Reveals"><PlainList :items="data.reveals" /></KvRow>
    <KvRow label="Scene"><PlainList :items="data.scene" /></KvRow>
    <KvRow label="Threads"><PlainList :items="data.threads" /></KvRow>
    <KvRow label="Milestones"><PlainList :items="data.milestones" /></KvRow>
    <KvRow v-if="data.planned_exits.length" label="Planned exits">
      <PlainList :items="data.planned_exits" />
    </KvRow>
    <KvRow v-if="data.beat" label="Beat" :text="data.beat" />
    <KvRow label="Scene closed" :text="data.scene_closed" />
    <KvRow v-if="data.arc" label="Arc">
      <b>{{ data.arc }}</b>
    </KvRow>
  </dl>
</template>
