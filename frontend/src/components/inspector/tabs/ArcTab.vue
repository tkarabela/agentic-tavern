<script setup lang="ts">
import type { SessionState } from "@/api/types";
import ChipList from "@/components/common/ChipList.vue";
import KvRow from "@/components/common/KvRow.vue";
import PlainList from "@/components/common/PlainList.vue";
import { charName, threadTitle } from "@/lib/session";

import PendingStage from "../PendingStage.vue";

const props = defineProps<{ state: SessionState }>();
const names = (ids: readonly string[]) => ids.map((id) => charName(props.state, id));
const threads = (ids: readonly string[]) => ids.map((id) => threadTitle(props.state, id));
</script>

<template>
  <PendingStage v-if="!state.arc" :state="state" stage="director" />
  <template v-else>
    <div class="box">
      <h3>Premise</h3>
      <p class="nl">{{ state.arc.premise }}</p>
      <dl class="kv">
        <KvRow label="Central question">
          <b class="nl">{{ state.arc.central_question }}</b>
        </KvRow>
        <KvRow label="Themes"><ChipList :items="state.arc.themes" /></KvRow>
        <KvRow label="Pacing" :text="state.arc.pacing_notes" />
      </dl>
      <h4>Open questions</h4>
      <PlainList :items="state.arc.open_questions" />
    </div>

    <h3>Milestones</h3>
    <div v-for="m in state.arc.milestones" :key="m.id" class="milestone box">
      <b>{{ m.id }} · {{ m.title }}</b>
      <p class="nl">{{ m.summary }}</p>
      <dl class="kv">
        <KvRow label="Preconditions"><PlainList :items="m.preconditions" /></KvRow>
        <KvRow label="Completed when" :text="m.completion_condition" />
        <KvRow label="Characters"><ChipList :items="names(m.involved_character_ids)" /></KvRow>
        <KvRow label="Threads"><ChipList :items="threads(m.thread_ids)" /></KvRow>
      </dl>
    </div>

    <h3>Surprise candidates</h3>
    <div class="box">
      <table>
        <tbody>
          <tr>
            <th>Surprise</th>
            <th>Cause / foreshadowing</th>
            <th>NPC motive</th>
            <th>Cost</th>
            <th>Consequence</th>
            <th>Choice offered</th>
          </tr>
          <tr v-for="x in state.arc.surprises" :key="x.id">
            <td>
              <b>{{ x.id }} · {{ x.title }}</b
              ><br /><span class="nl">{{ x.description }}</span
              ><br />
              <ChipList :items="[threadTitle(state, x.affected_thread_id)]" />
            </td>
            <td class="nl">{{ x.cause_foreshadowing }}</td>
            <td class="nl">{{ x.npc_motive }}</td>
            <td class="nl">{{ x.cost }}</td>
            <td class="nl">{{ x.observable_consequence }}</td>
            <td class="nl">{{ x.player_choice_offered }}</td>
          </tr>
        </tbody>
      </table>
    </div>

    <div class="grid" style="margin-top: 12px">
      <div class="box">
        <h3>Possible endings</h3>
        <p v-for="(e, i) in state.arc.possible_endings" :key="i">
          <b>{{ e.title }}</b
          ><br /><span class="nl">{{ e.description }}</span
          ><br />
          <span class="muted">If:</span> <span class="nl">{{ e.conditions }}</span>
        </p>
      </div>
      <div class="box">
        <h3>Replan triggers</h3>
        <PlainList :items="state.arc.replan_triggers" />
      </div>
    </div>
  </template>
</template>
