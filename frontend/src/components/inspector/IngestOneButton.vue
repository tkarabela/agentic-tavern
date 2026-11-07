<script setup lang="ts">
import { useInspectorStore } from "@/stores/inspector";

defineProps<{ cardId: string }>();
const store = useInspectorStore();
</script>

<template>
  <button
    type="button"
    class="secondary ingest-one"
    :disabled="store.ingesting"
    title="Ingest only this card for the player in the form (adds to the loaded run if it is the same player)"
    @click="store.startIngest([cardId])"
  >
    ⟳ Ingest this card
  </button>
</template>
