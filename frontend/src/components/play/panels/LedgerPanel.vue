<script setup lang="ts">
import { computed } from "vue";

import type { GameWorld } from "@/api/types";
import { entityName } from "@/lib/game";
import { useGameStore } from "@/stores/game";

import NameChips from "../NameChips.vue";

const props = defineProps<{ world: GameWorld }>();
const game = useGameStore();
const newestFirst = computed(() => [...props.world.ledger].reverse());
// TASK-051: where it happened (the place's name now, else as written then) and who did it
const where = (placeId: string, location: string): string =>
  placeId ? `${entityName(props.world, placeId)} [${placeId}]` : location;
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
      <td>
        {{ e.id }}
        <div class="muted">T{{ e.turn }} · sc {{ e.scene }}</div>
      </td>
      <td>
        <span class="nl">{{ e.description }}</span>
        <div v-if="e.place_id || e.location || e.actor_ids.length" class="muted">
          {{ where(e.place_id, e.location)
          }}{{ e.actor_ids.length ? ` · by ${e.actor_ids.map(game.nameOf).join(", ")}` : "" }}
        </div>
      </td>
      <td>
        <span class="chip">{{ e.source }}</span>
        <span v-if="!e.public" class="chip inferred" title="known only to its witnesses">private</span>
        <span
          v-if="e.scope === 'confidential'"
          class="chip inferred"
          title="told in confidence: the actor chose who would know (TASK-058)"
          >in confidence</span
        >
      </td>
      <td><NameChips :ids="e.witness_ids" /></td>
    </tr>
  </table>
</template>
