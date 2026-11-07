<script setup lang="ts">
import { onMounted } from "vue";

import { errorMessage } from "@/api/client";
import CardListPanel from "@/components/inspector/CardListPanel.vue";
import CardView from "@/components/inspector/CardView.vue";
import GamesPanel from "@/components/inspector/GamesPanel.vue";
import ModelStatus from "@/components/inspector/ModelStatus.vue";
import PlayerPanel from "@/components/inspector/PlayerPanel.vue";
import RunsPanel from "@/components/inspector/RunsPanel.vue";
import { useInspectorStore } from "@/stores/inspector";
import { useModelsStore } from "@/stores/models";

const store = useInspectorStore();

onMounted(() => {
  document.title = "Agentic Tavern Inspector";
  useModelsStore().watch();
  store.init().catch((e: unknown) => (store.status = errorMessage(e)));
});
</script>

<template>
  <header class="topbar">
    <h1>Agentic Tavern <span class="muted">· ingestion inspector</span></h1>
    <div class="muted">{{ store.status }}</div>
    <ModelStatus />
  </header>
  <div class="layout">
    <aside class="sidebar">
      <PlayerPanel />
      <RunsPanel />
      <GamesPanel />
      <CardListPanel />
    </aside>
    <main class="main">
      <CardView />
    </main>
  </div>
</template>
