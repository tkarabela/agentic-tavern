<script setup lang="ts">
import { computed } from "vue";

const props = defineProps<{ items: readonly (string | null | undefined)[] | null | undefined }>();
const shown = computed(() => (props.items ?? []).filter((i): i is string => i !== "" && i != null));
</script>

<template>
  <template v-if="shown.length">
    <span v-for="(item, i) in shown" :key="i" class="chip">{{ item }}</span>
  </template>
  <span v-else class="muted">—</span>
</template>
