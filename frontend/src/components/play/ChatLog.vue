<script setup lang="ts">
// The transcript; it follows new entries while the reader is near the bottom.
import { nextTick, ref, watch } from "vue";

import { useGameStore } from "@/stores/game";

import ChatEntry from "./ChatEntry.vue";
import SwipeBar from "./SwipeBar.vue";

const game = useGameStore();
const el = ref<HTMLElement | null>(null);

watch(
  () => [game.entries, game.notices.length, game.busy, game.currentStep],
  () => {
    const c = el.value;
    if (c && c.scrollHeight - c.scrollTop - c.clientHeight < 160) {
      void nextTick(() => (c.scrollTop = c.scrollHeight));
    }
  },
  { flush: "pre" }, // measure before the DOM grows
);
</script>

<template>
  <div ref="el" class="chat">
    <div v-if="!game.id" class="empty">
      Start a game from the <RouterLink to="/">inspector</RouterLink> (▶ Play on a card's Overview).
    </div>
    <ChatEntry v-for="e in game.entries" :key="e.id" :entry="e" />
    <SwipeBar />
    <div v-for="(n, i) in game.notices" :key="`notice-${String(i)}`" class="msg system nl">{{ n }}</div>
    <div v-if="game.busy && !game.streaming" class="msg system typing">
      {{ game.currentStep || "working" }}…
    </div>
  </div>
</template>
