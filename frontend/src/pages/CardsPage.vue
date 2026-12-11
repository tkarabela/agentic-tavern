<script setup lang="ts">
// TASK-104.6: the cards: the list (with New card and Import), and the chosen card in two parts: the raw card (the
// input, editable) and what ingestion made of it (the analysed outputs).
import { computed, onMounted, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";

import { call, client, errorMessage, sendFile } from "@/api/client";
import type { CardSaved } from "@/api/types";
import CardAnalysis from "@/components/cards/CardAnalysis.vue";
import CardEditor from "@/components/cards/CardEditor.vue";
import { cardRoute } from "@/router";
import { avatarUrl, useLibraryStore } from "@/stores/library";

const library = useLibraryStore();
const route = useRoute();
const router = useRouter();
const part = ref<"card" | "analysis">("card");
const message = ref("");

const cardId = computed(() => (typeof route.params.id === "string" ? route.params.id : ""));
const card = computed(() => library.cards.find((c) => c.card_id === cardId.value) ?? null);
const errors = computed(() => Object.entries(library.cardErrors));

onMounted(() => {
  document.title = "Cards — Agentic Tavern";
  Promise.all([library.refreshCards(), library.refreshPlayers()])
    .then(() => {
      const first = library.cards[0];
      if (!cardId.value && first) void router.replace(cardRoute(first.card_id));
    })
    .catch((e: unknown) => (library.status = errorMessage(e)));
});
watch(cardId, () => (message.value = ""));

async function opened(saved: CardSaved): Promise<void> {
  await library.refreshCards();
  part.value = "card";
  await router.push(cardRoute(saved.card_id));
}

async function newCard(): Promise<void> {
  try {
    await opened(
      await call(
        client.POST("/api/cards", {
          body: { spec: "chara_card_v2", spec_version: "2.0", data: { name: "New card" } },
        }),
      ),
    );
  } catch (e) {
    message.value = errorMessage(e);
  }
}

async function importCard(ev: Event): Promise<void> {
  const input = ev.target as HTMLInputElement;
  const file = input.files?.[0];
  input.value = "";
  if (!file) return;
  try {
    await opened(
      await sendFile<CardSaved>(`/api/cards/import?name=${encodeURIComponent(file.name)}`, file, "POST"),
    );
  } catch (e) {
    message.value = errorMessage(e);
  }
}
</script>

<template>
  <div class="layout">
    <aside class="sidebar">
      <div class="sidebar-actions">
        <button type="button" class="secondary" @click="newCard">+ New card</button>
        <label class="button secondary" title="A .png or .json character card">
          Import…
          <input type="file" accept=".png,.json,image/png,application/json" hidden @change="importCard" />
        </label>
      </div>
      <div v-if="errors.length" class="warn small">
        <div v-for="[file, err] in errors" :key="file">{{ file }}: {{ err }}</div>
      </div>
      <ul class="card-list">
        <li v-for="c in library.cards" :key="c.card_id" :class="{ active: c.card_id === cardId }">
          <RouterLink :to="cardRoute(c.card_id)" class="row-link">
            <img v-if="c.avatar" class="avatar" :src="avatarUrl(c.card_id)" alt="" loading="lazy" />
            <div v-else class="avatar"></div>
            <div class="meta">
              <div class="name">{{ c.name }}</div>
              <div class="muted small">
                {{ c.greetings }} opening{{ c.greetings === 1 ? "" : "s" }} ·
                {{ c.total_chars.toLocaleString() }}
                chars
              </div>
            </div>
          </RouterLink>
        </li>
      </ul>
    </aside>
    <main class="main">
      <div v-if="message" class="error-box">{{ message }}</div>
      <div v-if="!card" class="empty">
        {{ library.cards.length ? "Choose a card." : "No cards yet: make or import one." }}
      </div>
      <template v-else>
        <div class="card-head">
          <h2>{{ card.name }}</h2>
          <span class="muted">{{ card.source_file }}</span>
          <RouterLink :to="{ name: 'home', query: { card: card.card_id } }" class="button"
            >▶ New game</RouterLink
          >
        </div>
        <nav class="tabs">
          <button type="button" :class="{ active: part === 'card' }" @click="part = 'card'">
            Card (input)
          </button>
          <button type="button" :class="{ active: part === 'analysis' }" @click="part = 'analysis'">
            Analysis (output)
          </button>
        </nav>
        <CardEditor
          v-if="part === 'card'"
          :key="card.card_id"
          :card-id="card.card_id"
          :avatar="card.avatar"
        />
        <CardAnalysis v-else :card="card" />
      </template>
    </main>
  </div>
</template>
