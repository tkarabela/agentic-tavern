<script setup lang="ts">
import type { SessionState } from "@/api/types";
import ChipList from "@/components/common/ChipList.vue";
import { charName } from "@/lib/session";

import PendingStage from "../PendingStage.vue";

const props = defineProps<{ state: SessionState }>();
const names = (ids: readonly string[]) => ids.map((id) => charName(props.state, id));
</script>

<template>
  <PendingStage v-if="!state.events.length" :state="state" stage="director" />
  <div v-else class="box">
    <table>
      <tbody>
        <tr>
          <th>ID</th>
          <th>When</th>
          <th>Where</th>
          <th>What</th>
          <th>Actors</th>
          <th>Witnesses</th>
          <th>Source</th>
        </tr>
        <tr v-for="e in state.events" :key="e.id">
          <td>{{ e.id }}</td>
          <td>{{ e.when }}</td>
          <td class="nl">{{ e.where }}</td>
          <td class="nl">{{ e.description }}</td>
          <td><ChipList :items="names(e.actor_ids)" /></td>
          <td><ChipList :items="names(e.witness_ids)" /></td>
          <td>
            <span class="chip" :class="e.provenance">{{ e.provenance }}</span>
          </td>
        </tr>
      </tbody>
    </table>
  </div>
</template>
