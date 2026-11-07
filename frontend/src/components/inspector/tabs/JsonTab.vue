<script setup lang="ts">
import type { SessionState } from "@/api/types";

defineProps<{ state: SessionState }>();
</script>

<template>
  <pre>{{ JSON.stringify(state, null, 2) }}</pre>
</template>
