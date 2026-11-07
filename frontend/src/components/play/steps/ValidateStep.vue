<script setup lang="ts">
import type { StepOf } from "@/api/types";

defineProps<{ data: StepOf<"validate"> }>();
</script>

<template>
  <template v-if="data.warnings.length">
    <div v-for="(w, i) in data.warnings" :key="i" class="warn">{{ w }}</div>
  </template>
  <span v-else class="muted">No issues found.</span>
</template>
