<script setup lang="ts">
// TASK-104.6: the home screen: a new game, and the games played so far.
import { computed, onMounted } from "vue";
import { useRoute } from "vue-router";

import { errorMessage } from "@/api/client";
import NewGame from "@/components/home/NewGame.vue";
import { playRoute } from "@/router";
import { avatarUrl, useLibraryStore } from "@/stores/library";

const library = useLibraryStore();
const route = useRoute();
const cardId = computed(() => (typeof route.query.card === "string" ? route.query.card : undefined));
const avatars = computed(() => new Set(library.cards.filter((c) => c.avatar).map((c) => c.card_id)));

onMounted(() => {
  document.title = "Agentic Tavern";
  Promise.all([library.refreshCards(), library.refreshPlayers(), library.refreshGames()]).catch(
    (e: unknown) => (library.status = errorMessage(e)),
  );
});

const when = (updated: number) => new Date(updated * 1000).toLocaleString();
</script>

<template>
  <main class="page">
    <NewGame :card-id="cardId" />
    <section class="panel">
      <h2>Games</h2>
      <p v-if="library.games === null" class="muted">Loading…</p>
      <p v-else-if="!library.games.length" class="muted">No games yet.</p>
      <table v-else class="games-table">
        <tbody>
          <tr>
            <th></th>
            <th>Game</th>
            <th>Card</th>
            <th>Player</th>
            <th>Turn</th>
            <th>Last played</th>
          </tr>
          <tr v-for="g in library.games" :key="g.game_id">
            <td>
              <img v-if="avatars.has(g.card_id)" class="avatar small" :src="avatarUrl(g.card_id)" alt="" />
            </td>
            <td>
              <RouterLink :to="playRoute(g.game_id)">{{ g.title || g.game_id }}</RouterLink>
            </td>
            <td>{{ library.cardName(g.card_id) || "—" }}</td>
            <td>{{ g.player_name }}</td>
            <td>{{ g.turn }}</td>
            <td class="muted">{{ when(g.updated) }}</td>
          </tr>
        </tbody>
      </table>
    </section>
  </main>
</template>
