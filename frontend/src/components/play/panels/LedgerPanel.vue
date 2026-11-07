<script setup lang="ts">
import { computed } from "vue";

import type { GameWorld } from "@/api/types";

import NameChips from "../NameChips.vue";

const props = defineProps<{ world: GameWorld }>();
const newestFirst = computed(() => [...props.world.ledger].reverse());
</script>

<template>
  <table>
    <tr>
      <th>ID</th>
      <th>Event</th>
      <th>Source</th>
      <th>Witnesses</th>
    </tr>
    <tr v-for="e in newestFirst" :key="e.id">
      <td>{{ e.id }}</td>
      <td class="nl">{{ e.description }}</td>
      <td>
        <span class="chip">{{ e.source }}</span>
      </td>
      <td><NameChips :ids="e.witness_ids" /></td>
    </tr>
  </table>
</template>
