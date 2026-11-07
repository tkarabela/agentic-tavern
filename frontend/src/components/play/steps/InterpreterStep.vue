<script setup lang="ts">
import type { StepOf } from "@/api/types";
import KvRow from "@/components/common/KvRow.vue";
import PlainList from "@/components/common/PlainList.vue";
import { useGameStore } from "@/stores/game";

import NameChips from "../NameChips.vue";

defineProps<{ data: StepOf<"interpreter"> }>();
const game = useGameStore();
</script>

<template>
  <dl class="kv">
    <KvRow label="Summary" :text="data.summary" />
    <KvRow label="Speech" :text="data.speech" />
    <KvRow label="Actions"><PlainList :items="data.physical_actions" /></KvRow>
    <KvRow label="NPCs perceive" :text="data.observable_by_npcs" />
    <KvRow
      v-if="data.private_speech"
      :label="`Privately, to ${data.private_to_ids.map(game.nameOf).join(', ')}`"
      :text="data.private_speech"
    />
    <KvRow label="Addressed"><NameChips :ids="data.addressed_character_ids" /></KvRow>
    <KvRow label="Targets"><NameChips :ids="data.target_ids" /></KvRow>
    <KvRow v-if="data.bluffs.length" label="Bluffs"><PlainList :items="data.bluffs" /></KvRow>
    <KvRow label="Materiality">
      <span class="chip">{{ data.materiality }}</span>
      <template v-if="data.leaves_scene">{{ " " }}<span class="chip">leaves scene</span></template>
    </KvRow>
    <KvRow v-if="data.ooc_request !== 'none'" label="OOC">
      <span class="chip">{{ data.ooc_request }}</span> <span class="nl">{{ data.ooc_note }}</span>
    </KvRow>
    <KvRow v-else label="OOC" :text="data.ooc_note" />
  </dl>
  <h4>Attempted world changes</h4>
  <table v-if="data.proposed_events.length">
    <tr v-for="(p, i) in data.proposed_events" :key="i">
      <td class="nl">{{ p.description }}</td>
      <td>
        <span class="chip" :class="`feas-${p.feasibility}`">{{ p.feasibility }}</span>
      </td>
      <td class="nl">{{ p.reason }}</td>
    </tr>
  </table>
  <span v-else class="muted">—</span>
</template>
