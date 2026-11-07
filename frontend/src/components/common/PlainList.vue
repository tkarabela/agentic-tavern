<script setup lang="ts">
defineProps<{ items: readonly string[] | null | undefined }>();
</script>

<template>
  <ul v-if="items?.length" class="plain">
    <li v-for="(item, i) in items" :key="i" class="nl">{{ item }}</li>
  </ul>
  <span v-else class="muted">—</span>
</template>
