<script setup lang="ts">
import type { StepOf } from "@/api/types";
import KvRow from "@/components/common/KvRow.vue";
import PlainList from "@/components/common/PlainList.vue";

defineProps<{ data: StepOf<"arc_planner"> }>();
</script>

<template>
  <dl class="kv">
    <KvRow label="Title" :text="data.title" />
    <KvRow label="Previous chapter" :text="data.previous_summary" />
    <KvRow label="Time skip" :text="data.time_skip" />
    <KvRow label="Opens at" :text="`${data.scene.location} — ${data.scene.time}`" />
    <KvRow label="Scene goal" :text="data.scene.scene_goal" />
    <KvRow label="Premise" :text="data.arc.premise" />
    <KvRow label="Central question" :text="data.arc.central_question" />
    <KvRow v-if="data.carried_over.length" label="Carried over">
      <PlainList :items="data.carried_over" />
    </KvRow>
    <KvRow v-if="data.dropped.length" label="Dropped"><PlainList :items="data.dropped" /></KvRow>
    <KvRow label="New threads">
      <PlainList :items="data.new_threads.map((t) => `${t.id}: ${t.title} — ${t.stakes}`)" />
    </KvRow>
    <KvRow label="Milestones">
      <PlainList :items="data.arc.milestones.map((m) => `${m.id}: ${m.title}`)" />
    </KvRow>
    <KvRow label="Endings"><PlainList :items="data.arc.possible_endings.map((e) => e.title)" /></KvRow>
  </dl>
</template>
