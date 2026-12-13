<script setup lang="ts">
// TASK-117.3: the Player tab, editing: step 2's integration of the player into the world, and what each NPC knows
// and feels about them.
import { computed } from "vue";

import { charName } from "@/lib/session";
import { useAnalysisEditStore } from "@/stores/analysisEdit";

import KnowledgeRows from "./KnowledgeRows.vue";
import LinesField from "./LinesField.vue";
import TextField from "./TextField.vue";

const edit = useAnalysisEditStore();
const s = computed(() => (edit.step === 2 ? edit.draft : null));
const p = computed(() => s.value?.player_integration ?? null);
</script>

<template>
  <div v-if="s && p" class="grid">
    <div class="box">
      <h3>Integration into the world</h3>
      <TextField v-model="p.in_world_role" label="In-world role" :rows="2" />
      <TextField v-model="p.adapted_background" label="Adapted background" :rows="3" />
      <TextField v-model="p.reason_present" label="Why present" :rows="2" />
      <LinesField v-model="p.hooks" label="Hooks" hint="opportunities, never decisions; one per line" />
      <LinesField v-model="p.friction_points" label="Friction points" />
      <LinesField v-model="p.undecided_player_intent" label="Must stay undecided" />
    </div>
    <div class="box">
      <h3>What each NPC knows / feels about the player</h3>
      <div v-for="(v, i) in p.npc_views" :key="i" class="npc-view">
        <h4>{{ charName(s, v.character_id) }}</h4>
        <TextField v-model="v.history_with_player" label="History" :rows="2" />
        <TextField v-model="v.stance" label="Stance" :rows="2" />
        <KnowledgeRows v-model="v.beliefs" label="Beliefs" />
      </div>
    </div>
  </div>
  <div v-else class="empty">
    The player's integration is step 2's, per player and opening: Prepare the card for a player, then edit it
    with that preparation shown.
  </div>
</template>
