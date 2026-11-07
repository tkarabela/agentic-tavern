<script setup lang="ts">
import type { SessionState } from "@/api/types";
import KnowledgeList from "@/components/common/KnowledgeList.vue";
import KvRow from "@/components/common/KvRow.vue";
import PlainList from "@/components/common/PlainList.vue";
import { PLAYER_FIELDS } from "@/lib/player";
import { charName } from "@/lib/session";

import PendingStage from "../PendingStage.vue";

defineProps<{ state: SessionState }>();
</script>

<template>
  <div class="grid">
    <div class="box">
      <h3>Player profile (input)</h3>
      <dl class="kv">
        <KvRow v-for="k in PLAYER_FIELDS" :key="k" :label="k.replace(/_/g, ' ')" :text="state.player[k]" />
      </dl>
    </div>
    <div class="box">
      <h3>Integration into the world</h3>
      <template v-if="state.player_integration">
        <dl class="kv">
          <KvRow label="In-world role" :text="state.player_integration.in_world_role" />
          <KvRow label="Adapted background" :text="state.player_integration.adapted_background" />
          <KvRow label="Why present" :text="state.player_integration.reason_present" />
        </dl>
        <h4>Hooks (opportunities, not decisions)</h4>
        <PlainList :items="state.player_integration.hooks" />
        <h4>Friction points</h4>
        <PlainList :items="state.player_integration.friction_points" />
        <h4>Must stay undecided</h4>
        <PlainList :items="state.player_integration.undecided_player_intent" />
      </template>
      <PendingStage v-else :state="state" stage="player" />
    </div>
    <div v-if="state.player_integration" class="box" style="grid-column: 1 / -1">
      <h3>What each NPC knows / feels about the player</h3>
      <table>
        <tbody>
          <tr>
            <th>Character</th>
            <th>History</th>
            <th>Stance</th>
            <th>Beliefs</th>
          </tr>
          <tr v-for="v in state.player_integration.npc_views" :key="v.character_id">
            <td>
              <b>{{ charName(state, v.character_id) }}</b>
            </td>
            <td class="nl">{{ v.history_with_player }}</td>
            <td class="nl">{{ v.stance }}</td>
            <td><KnowledgeList :items="v.beliefs" /></td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>
</template>
