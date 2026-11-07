<script setup lang="ts">
import { computed } from "vue";

import type { CharacterRecord, GameWorld } from "@/api/types";
import { useGameStore } from "@/stores/game";

const props = defineProps<{ world: GameWorld; characters: CharacterRecord[] }>();
const game = useGameStore();
const who = computed(() => [...props.characters.map((c) => c.id), "player"]);
const knows = (id: string, eventId: string) => props.world.knowledge[id]?.includes(eventId) ?? false;
</script>

<template>
  <p class="muted">Who knows which ledger event first-hand (witnessed, or told via a reveal).</p>
  <div class="matrix-wrap">
    <table class="matrix">
      <tr>
        <th>Event</th>
        <th v-for="id in who" :key="id" :title="game.nameOf(id)">{{ game.nameOf(id).split(" ")[0] }}</th>
      </tr>
      <tr v-for="e in world.ledger" :key="e.id">
        <td>
          <span class="muted">{{ e.id }}</span> {{ e.description }}
        </td>
        <td v-for="id in who" :key="id" class="cell">{{ knows(id, e.id) ? "●" : "" }}</td>
      </tr>
    </table>
  </div>
</template>
