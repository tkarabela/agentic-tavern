<script setup lang="ts">
import type { StepOf } from "@/api/types";
import KvRow from "@/components/common/KvRow.vue";
import PlainList from "@/components/common/PlainList.vue";

import BeatSheetView from "../BeatSheetView.vue";

defineProps<{ data: StepOf<"writer"> }>();
</script>

<template>
  <dl class="kv">
    <KvRow label="Model" :text="data.model" />
    <KvRow label="Purpose" :text="data.purpose" />
    <KvRow v-if="data.correction" label="Rewrite notes">
      <div class="warn">{{ data.correction }}</div>
    </KvRow>
    <KvRow v-if="data.retry_reason" label="Retried because" :text="data.retry_reason" />
    <KvRow v-if="data.warnings.length" label="Warnings"><PlainList :items="data.warnings" /></KvRow>
  </dl>
  <details>
    <summary class="muted">beat sheet it was given</summary>
    <BeatSheetView :sheet="data.beat_sheet" />
  </details>
</template>
