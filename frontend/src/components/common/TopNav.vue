<script setup lang="ts">
import { onMounted, watch } from "vue";
import { useRoute } from "vue-router";

import ModelStatus from "@/components/common/ModelStatus.vue";
import { useLibraryStore } from "@/stores/library";
import { useModelsStore } from "@/stores/models";

const library = useLibraryStore();
const route = useRoute();
// a message belongs to the screen it was made on (a card or a player saved under a new id stays on it)
watch(
  () => route.name,
  () => (library.status = ""),
);
onMounted(() => {
  useModelsStore().watch();
});
</script>

<template>
  <header class="topbar">
    <nav class="nav">
      <span class="brand">Agentic Tavern</span>
      <RouterLink to="/" class="nav-link" exact-active-class="active">Games</RouterLink>
      <RouterLink :to="{ name: 'cards' }" class="nav-link" active-class="active">Cards</RouterLink>
      <RouterLink :to="{ name: 'players' }" class="nav-link" active-class="active">Players</RouterLink>
      <RouterLink :to="{ name: 'settings' }" class="nav-link" active-class="active">Settings</RouterLink>
    </nav>
    <div class="muted status-line" :title="library.status">{{ library.status }}</div>
    <ModelStatus />
  </header>
</template>
