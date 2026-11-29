<script setup lang="ts">
// TASK-040.2: what the time away did to the things of a place the scene came back to, before the prose.
import type { StepOf } from "@/api/types";
import KvRow from "@/components/common/KvRow.vue";
import PlainList from "@/components/common/PlainList.vue";
import { span } from "@/lib/game";

defineProps<{ data: StepOf<"time_away"> }>();
</script>

<template>
  <dl class="kv">
    <KvRow label="Place" :text="data.place" />
    <KvRow label="Left for" :text="span(data.away_minutes)" />
    <KvRow v-if="data.changes.length" label="Changes"><PlainList :items="data.changes" /></KvRow>
    <KvRow v-else label="Changes" text="(nothing changed)" />
  </dl>
</template>
