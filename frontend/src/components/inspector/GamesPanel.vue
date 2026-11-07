<script setup lang="ts">
import { playRoute } from "@/router";
import { useInspectorStore } from "@/stores/inspector";

const store = useInspectorStore();
</script>

<template>
  <section class="panel">
    <h2>Games</h2>
    <ul class="game-list">
      <li v-if="store.games === null" class="muted">Loading…</li>
      <li v-else-if="!store.games.length" class="muted">No games yet.</li>
      <li v-for="g in store.games ?? []" :key="g.game_id">
        <RouterLink :to="playRoute(g.game_id)">{{ g.title }}</RouterLink>
        {{ " " }}<span class="muted">· turn {{ g.turn }} · {{ g.created_at.replace("T", " ") }}</span>
      </li>
    </ul>
  </section>
</template>
