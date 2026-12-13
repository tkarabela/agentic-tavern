<script setup lang="ts">
// TASK-117.3: the Director arc tab, editing: step 2's threads and arc, the milestones (the last is the chapter's
// climax), surprises and endings as rows.
import { computed } from "vue";

import type { Milestone } from "@/api/types";
import { nextId } from "@/lib/analysisEdit";
import { useAnalysisEditStore } from "@/stores/analysisEdit";

import LinesField from "./LinesField.vue";
import TextField from "./TextField.vue";

const edit = useAnalysisEditStore();
const s = computed(() => (edit.step === 2 ? edit.draft : null));
const arc = computed(() => s.value?.arc ?? null);

function addThread(): void {
  const threads = s.value?.threads;
  if (threads)
    threads.push({
      id: nextId(
        "t",
        threads.map((t) => t.id),
      ),
      title: "",
      description: "",
      stakes: "",
      involved_character_ids: [],
    });
}

function addMilestone(): void {
  const ms = arc.value?.milestones;
  if (ms)
    ms.push({
      id: nextId(
        "m",
        ms.map((m) => m.id),
      ),
      title: "",
      summary: "",
      preconditions: [],
      completion_condition: "",
      involved_character_ids: [],
      thread_ids: [],
      weight: "main",
    } satisfies Milestone);
}

function move(list: unknown[], i: number, by: number): void {
  const j = i + by;
  if (j < 0 || j >= list.length) return;
  const [item] = list.splice(i, 1);
  list.splice(j, 0, item);
}

function addSurprise(): void {
  const list = arc.value?.surprises;
  if (list)
    list.push({
      id: nextId(
        "s",
        list.map((x) => x.id),
      ),
      title: "",
      description: "",
      cause_foreshadowing: "",
      npc_motive: "",
      cost: "",
      observable_consequence: "",
      affected_thread_id: "",
      player_choice_offered: "",
    });
}
</script>

<template>
  <template v-if="s && arc">
    <div class="box">
      <h3>Premise</h3>
      <TextField v-model="arc.premise" label="Premise" :rows="3" />
      <TextField v-model="arc.central_question" label="Central question" :rows="2" />
      <div class="row-half">
        <LinesField v-model="arc.themes" label="Themes" />
        <LinesField v-model="arc.open_questions" label="Open questions" />
      </div>
      <TextField v-model="arc.pacing_notes" label="Pacing" :rows="2" />
    </div>

    <h3>Threads</h3>
    <div v-for="(t, i) in s.threads" :key="i" class="box edit-item">
      <div class="row-half">
        <TextField v-model="t.id" label="Id" />
        <TextField v-model="t.title" label="Title" />
      </div>
      <TextField v-model="t.description" label="Description" :rows="2" />
      <TextField v-model="t.stakes" label="Stakes" :rows="2" />
      <LinesField
        v-model="t.involved_character_ids"
        label="Characters"
        hint="character ids, one per line; player for the player"
      />
      <button type="button" class="secondary" @click="s.threads.splice(i, 1)">Remove thread</button>
    </div>
    <button type="button" class="secondary" @click="addThread">+ Thread</button>

    <h3>Milestones <span class="hint">in order; the last is the chapter's climax</span></h3>
    <div v-for="(m, i) in arc.milestones" :key="i" class="box edit-item milestone-edit">
      <div class="row-half">
        <TextField v-model="m.id" label="Id" />
        <TextField
          v-model="m.title"
          :label="i === arc.milestones.length - 1 ? 'Title (the climax)' : 'Title'"
        />
      </div>
      <TextField v-model="m.summary" label="Summary" :rows="2" />
      <LinesField v-model="m.preconditions" label="Preconditions" />
      <TextField v-model="m.completion_condition" label="Completed when" :rows="2" />
      <div class="row-half">
        <LinesField
          v-model="m.involved_character_ids"
          label="Characters"
          hint="character ids, one per line"
        />
        <LinesField v-model="m.thread_ids" label="Threads" hint="thread ids, one per line" />
      </div>
      <label class="field"
        >Weight
        <select v-model="m.weight">
          <option value="main">main</option>
          <option value="minor">minor</option>
        </select>
      </label>
      <div class="edit-actions">
        <button type="button" class="secondary" :disabled="i === 0" @click="move(arc.milestones, i, -1)">
          ↑ Earlier
        </button>
        <button
          type="button"
          class="secondary"
          :disabled="i === arc.milestones.length - 1"
          @click="move(arc.milestones, i, 1)"
        >
          ↓ Later
        </button>
        <button type="button" class="secondary" @click="arc.milestones.splice(i, 1)">Remove milestone</button>
      </div>
    </div>
    <button type="button" class="secondary" @click="addMilestone">+ Milestone</button>

    <h3>Surprise candidates</h3>
    <div v-for="(x, i) in arc.surprises" :key="i" class="box edit-item">
      <div class="row-half">
        <TextField v-model="x.id" label="Id" />
        <TextField v-model="x.title" label="Title" />
      </div>
      <TextField v-model="x.description" label="Description" :rows="2" />
      <div class="row-half">
        <TextField v-model="x.cause_foreshadowing" label="Cause / foreshadowing" :rows="2" />
        <TextField v-model="x.npc_motive" label="NPC motive" :rows="2" />
        <TextField v-model="x.cost" label="Cost" :rows="2" />
        <TextField v-model="x.observable_consequence" label="Consequence" :rows="2" />
        <TextField v-model="x.player_choice_offered" label="Choice offered" :rows="2" />
        <TextField v-model="x.affected_thread_id" label="Thread it alters" hint="a thread id" />
      </div>
      <button type="button" class="secondary" @click="arc.surprises.splice(i, 1)">Remove surprise</button>
    </div>
    <button type="button" class="secondary" @click="addSurprise">+ Surprise</button>

    <div class="grid" style="margin-top: 12px">
      <div class="box">
        <h3>Possible endings</h3>
        <div v-for="(e, i) in arc.possible_endings" :key="i" class="edit-item">
          <TextField v-model="e.title" label="Title" />
          <TextField v-model="e.description" label="Description" :rows="2" />
          <TextField v-model="e.conditions" label="If" :rows="2" />
          <button type="button" class="secondary" @click="arc.possible_endings.splice(i, 1)">
            Remove ending
          </button>
        </div>
        <button
          type="button"
          class="secondary small-btn"
          @click="arc.possible_endings.push({ title: '', description: '', conditions: '' })"
        >
          + Ending
        </button>
      </div>
      <div class="box">
        <h3>Replan triggers</h3>
        <LinesField v-model="arc.replan_triggers" label="Triggers" />
      </div>
    </div>
  </template>
  <div v-else class="empty">
    The director's arc is step 2's, per player and opening: Prepare the card for a player, then edit it with
    that preparation shown.
  </div>
</template>
