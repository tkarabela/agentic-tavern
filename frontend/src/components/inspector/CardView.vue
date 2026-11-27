<script setup lang="ts">
import { computed, type Component } from "vue";
import { useRouter } from "vue-router";

import { playRoute } from "@/router";

import { SUBTABS, type SubTab, useInspectorStore } from "@/stores/inspector";

import IngestOneButton from "./IngestOneButton.vue";
import ArcTab from "./tabs/ArcTab.vue";
import CastTab from "./tabs/CastTab.vue";
import EventsTab from "./tabs/EventsTab.vue";
import JsonTab from "./tabs/JsonTab.vue";
import OverviewTab from "./tabs/OverviewTab.vue";
import PlayerTab from "./tabs/PlayerTab.vue";
import RawCardTab from "./tabs/RawCardTab.vue";
import TraceTab from "./tabs/TraceTab.vue";

const store = useInspectorStore();

// every tab but "raw" shows the ingested state and takes it as its `state` prop
const TABS: Record<Exclude<SubTab, "raw">, Component> = {
  overview: OverviewTab,
  cast: CastTab,
  player: PlayerTab,
  arc: ArcTab,
  events: EventsTab,
  trace: TraceTab,
  json: JsonTab,
};

const tabCards = computed(() => store.cards.filter((c) => store.states[c.card_id]));
const card = computed(() => store.selectedCard);
const state = computed(() => (card.value ? store.states[card.value.card_id] : undefined));
const router = useRouter();

/** TASK-047: a chat game of the card, played by the selected saved player; no ingestion needed. */
async function chat(cardId: string): Promise<void> {
  const gameId = await store.startChat(cardId);
  if (gameId) await router.push(playRoute(gameId));
}
const CHAT_TITLE =
  "A chat game: the card's own text and one writer call a turn, with tavern.toml's chat preset";
</script>

<template>
  <nav class="tabs">
    <button
      v-for="c in tabCards"
      :key="c.card_id"
      :class="{ active: store.selected === c.card_id }"
      @click="store.selected = c.card_id"
    >
      {{ c.name }}
    </button>
  </nav>
  <div class="card-view">
    <div v-if="!card" class="empty">
      Fill in the player profile and press <b>Ingest all cards</b>, or load a past run.
    </div>
    <template v-else>
      <div class="play-bar chat-bar">
        <button
          type="button"
          class="secondary"
          :disabled="!store.playerSlug"
          :title="
            store.playerSlug ? CHAT_TITLE : 'Save the player first: a chat game is played by a saved player'
          "
          @click="chat(card.card_id)"
        >
          💬 Chat with this card
        </button>
        <span class="muted">{{
          store.playerSlug ? `as ${store.player.name}, no ingestion` : "needs a saved player"
        }}</span>
      </div>
      <nav class="tabs subtabs">
        <button
          v-for="[key, label] in SUBTABS"
          :key="key"
          :class="{ active: store.sub === key }"
          @click="store.sub = key"
        >
          {{ label }}
        </button>
      </nav>
      <RawCardTab v-if="store.sub === 'raw'" :key="card.card_id" :card-id="card.card_id" />
      <div v-else-if="!state" class="empty">
        Not ingested yet in this run.<br /><br /><IngestOneButton :card-id="card.card_id" />
      </div>
      <template v-else>
        <div v-if="state.error" class="error-box"><b>Error:</b> {{ state.error }}</div>
        <component :is="TABS[store.sub]" :key="card.card_id" :state="state" />
      </template>
    </template>
  </div>
</template>
