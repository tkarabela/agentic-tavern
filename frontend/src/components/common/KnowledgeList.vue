<script setup lang="ts">
import type { Knowledge } from "@/api/types";

defineProps<{ items: readonly Knowledge[] | null | undefined }>();
</script>

<template>
  <ul v-if="items?.length" class="plain">
    <li v-for="(k, i) in items" :key="i">
      <span class="nl">{{ k.fact }}</span>
      {{ " " }}<span class="chip" :class="k.provenance">{{ k.provenance }}</span>
    </li>
  </ul>
  <span v-else class="muted">—</span>
</template>
