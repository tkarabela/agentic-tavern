<script setup lang="ts">
// TASK-055: what each character carries from the scenes that closed (the record lane's memory log), with the events
// each memory rests on, and the memories the checks dropped, with why.
import { computed, ref } from "vue";

import type { GameWorld } from "@/api/types";
import { useGameStore } from "@/stores/game";

const props = defineProps<{ world: GameWorld }>();
const game = useGameStore();

const who = computed(() => {
  const ids = [...props.world.memories, ...props.world.dropped_memories].map((m) => m.character_id);
  return [...new Set(ids)];
});
const picked = ref("");
const viewer = computed(() => (who.value.includes(picked.value) ? picked.value : (who.value[0] ?? "")));
const events = computed(() => new Map(props.world.ledger.map((e) => [e.id, e.description])));
const mine = computed(() => props.world.memories.filter((m) => m.character_id === viewer.value).reverse());
const dropped = computed(() =>
  props.world.dropped_memories.filter((m) => m.character_id === viewer.value).reverse(),
);
const source = (id: string): string => `${id} ${events.value.get(id) ?? "(no longer in the ledger)"}`;
</script>

<template>
  <p v-if="!who.length" class="muted">
    No memories yet. With <code>[memory] consolidation</code> on, each character who witnessed a scene gets
    one to five memories of it when the scene closes.
  </p>
  <template v-else>
    <nav class="tabs small">
      <button v-for="id in who" :key="id" :class="{ active: viewer === id }" @click="picked = id">
        {{ game.nameOf(id) }}
      </button>
    </nav>
    <table>
      <tr>
        <th>Scene</th>
        <th>Memory</th>
        <th>Sources</th>
      </tr>
      <tr v-for="m in mine" :key="m.id">
        <td>
          {{ m.scene + 1 }}
          <div class="muted">T{{ m.turn }} · {{ m.importance }}/10</div>
        </td>
        <td>
          <span class="nl">{{ m.text }}</span>
          <div v-if="m.claim_by" class="muted">as {{ game.nameOf(m.claim_by) }} told it</div>
          <div v-if="m.about.length" class="muted">about {{ m.about.map(game.nameOf).join(", ") }}</div>
        </td>
        <td>
          <div v-for="id in m.source_event_ids" :key="id" class="muted">{{ source(id) }}</div>
        </td>
      </tr>
    </table>
    <template v-if="dropped.length">
      <h4>Dropped by the checks</h4>
      <table>
        <tr v-for="(d, i) in dropped" :key="i">
          <td>{{ d.scene + 1 }}</td>
          <td>
            <span class="nl">{{ d.text }}</span>
            <div v-for="r in d.reasons" :key="r" class="warn">{{ r }}</div>
          </td>
          <td>
            <div v-for="id in d.source_event_ids" :key="id" class="muted">{{ source(id) }}</div>
          </td>
        </tr>
      </table>
    </template>
  </template>
</template>
