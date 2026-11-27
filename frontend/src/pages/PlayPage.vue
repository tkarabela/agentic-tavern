<script setup lang="ts">
// The game view: the chat with the pipeline's steps in between, the world beside it.
import { onMounted, onUnmounted, ref, watch, watchEffect } from "vue";
import { useRoute } from "vue-router";

import ChapterChoice from "@/components/play/ChapterChoice.vue";
import ChatLog from "@/components/play/ChatLog.vue";
import ChatComposer from "@/components/play/ChatComposer.vue";
import PlayHeader from "@/components/play/PlayHeader.vue";
import StatePanels from "@/components/play/StatePanels.vue";
import { storageGet, storageSet } from "@/lib/storage";
import { useGameStore } from "@/stores/game";
import { useModelsStore } from "@/stores/models";

const INTERNALS_KEY = "tavern.showInternals";

const route = useRoute();
const game = useGameStore();
const showInternals = ref(storageGet(INTERNALS_KEY, true));
watch(showInternals, (v) => {
  storageSet(INTERNALS_KEY, v);
});

watch(
  () => route.query.game,
  (id) => {
    game.open(typeof id === "string" && id ? id : null);
  },
  { immediate: true },
);
watchEffect(() => {
  document.title = game.world ? `${game.world.title} — Agentic Tavern` : "Agentic Tavern Game";
});
onMounted(() => {
  useModelsStore().watch();
});
onUnmounted(() => {
  game.close();
});
</script>

<template>
  <div class="play-page">
    <PlayHeader v-model:show-internals="showInternals" />
    <div class="play-layout" :class="{ 'chat-mode': game.isChat }">
      <section class="chat-col">
        <ChatLog :class="{ 'hide-internals': !showInternals }" />
        <ChapterChoice />
        <ChatComposer />
      </section>
      <aside v-if="!game.isChat" class="state-col">
        <StatePanels />
      </aside>
    </div>
  </div>
</template>
