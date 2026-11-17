<script setup lang="ts">
import type { StepOf } from "@/api/types";
import KvRow from "@/components/common/KvRow.vue";

defineProps<{ data: StepOf<"outcome"> }>();
</script>

<template>
  <dl class="kv">
    <KvRow label="How the chapter ended" :text="data.outcome" />
    <KvRow v-if="data.provisional" label="Noted at the climax" :text="data.provisional" />
  </dl>
</template>
