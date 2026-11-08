<script setup lang="ts">
import type { CharacterRecord, GameWorld } from "@/api/types";
import KvRow from "@/components/common/KvRow.vue";
import PlainList from "@/components/common/PlainList.vue";

defineProps<{ world: GameWorld; characters: CharacterRecord[] }>();
</script>

<template>
  <details v-for="c in characters" :key="c.id" class="box" open>
    <summary>
      <b>{{ `${c.name} ` }}</b>
      <template v-if="world.extras.some((x) => x.id === c.id)">
        <span
          v-if="c.role === 'mentioned'"
          class="chip inferred"
          title="introduced in play; voiced by the adjudicator"
        >
          introduced</span
        >
        <span v-else class="chip" title="introduced in play, now an actor">introduced · actor</span>{{ " " }}
      </template>
      <span v-if="world.scene.present_character_ids.includes(c.id)" class="chip">present</span>
      <span v-else class="chip inferred">away</span>{{ " " }}
      <span v-if="world.npc_state[c.id]?.mood" class="chip">{{ world.npc_state[c.id]?.mood }}</span>
    </summary>
    <dl class="kv">
      <KvRow label="Intent" :text="world.npc_state[c.id]?.current_intent" />
      <KvRow label="Toward player" :text="world.npc_state[c.id]?.stance_toward_player" />
      <KvRow label="Direction">
        <span class="secret nl">{{ world.actor_directions[c.id] }}</span>
      </KvRow>
      <KvRow
        label="Last spoke"
        :text="
          (world.npc_state[c.id]?.last_spoke_turn ?? -1) >= 0
            ? `turn ${String(world.npc_state[c.id]?.last_spoke_turn)}`
            : 'never'
        "
      />
      <KvRow label="Knows" :text="`${String(world.knowledge[c.id]?.length ?? 0)} events`" />
    </dl>
    <details>
      <summary class="muted">goals &amp; secrets</summary>
      <h4>Goals</h4>
      <PlainList :items="[...c.goals.immediate, ...c.goals.long_term]" />
      <h4 class="secret">Secrets</h4>
      <PlainList :items="c.secrets" />
    </details>
  </details>
</template>
