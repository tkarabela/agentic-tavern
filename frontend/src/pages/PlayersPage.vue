<script setup lang="ts">
// TASK-104.6: the player characters: the saved players, and the one chosen (or a new one) in the form.
import { computed, onMounted } from "vue";
import { useRoute, useRouter } from "vue-router";

import { errorMessage } from "@/api/client";
import PlayerForm from "@/components/players/PlayerForm.vue";
import { playerRoute } from "@/router";
import { portraitUrl, useLibraryStore } from "@/stores/library";

const library = useLibraryStore();
const route = useRoute();
const router = useRouter();

/** The player in the form: a saved one's slug, or "" for a new one. */
const slug = computed(() => (typeof route.params.slug === "string" ? route.params.slug : ""));
const entry = computed(() => library.players.find((p) => p.slug === slug.value) ?? null);

onMounted(() => {
  document.title = "Players — Agentic Tavern";
  library
    .refreshPlayers()
    .then(() => {
      const first = library.players[0];
      if (!slug.value && first && route.query.new === undefined) void router.replace(playerRoute(first.slug));
    })
    .catch((e: unknown) => (library.status = errorMessage(e)));
});
</script>

<template>
  <div class="layout">
    <aside class="sidebar">
      <div class="sidebar-actions">
        <RouterLink :to="{ name: 'players', query: { new: '1' } }" class="button secondary"
          >+ New player</RouterLink
        >
      </div>
      <ul class="card-list">
        <li v-for="p in library.players" :key="p.slug" :class="{ active: p.slug === slug }">
          <RouterLink :to="playerRoute(p.slug)" class="row-link">
            <img v-if="p.portrait" class="avatar" :src="portraitUrl(p.slug, Math.round(p.updated))" alt="" />
            <div v-else class="avatar"></div>
            <div class="meta">
              <div class="name">{{ p.profile.name }}</div>
              <div class="muted small">{{ p.profile.pronouns }}</div>
            </div>
          </RouterLink>
        </li>
      </ul>
    </aside>
    <main class="main">
      <PlayerForm :key="slug || 'new'" :entry="entry" />
    </main>
  </div>
</template>
