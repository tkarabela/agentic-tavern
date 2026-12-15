<script setup lang="ts">
// TASK-117.3: the Events tab, editing: step 2's seed events, one row each.
import { computed } from "vue";

import { nextId } from "@/lib/analysisEdit";
import { useAnalysisEditStore } from "@/stores/analysisEdit";

import LinesField from "./LinesField.vue";
import TextField from "./TextField.vue";

const edit = useAnalysisEditStore();
const s = computed(() => (edit.step === 2 ? edit.draft : null));

function add(): void {
  const events = s.value?.events;
  if (events)
    events.push({
      id: nextId(
        "e",
        events.map((e) => e.id),
      ),
      when: "backstory",
      where: "",
      actor_ids: [],
      description: "",
      witness_ids: [],
      provenance: "card",
    });
}
</script>

<template>
  <template v-if="s">
    <div v-for="(e, i) in s.events" :key="i" class="box edit-item">
      <div class="row-half">
        <TextField v-model="e.id" label="Id" />
        <TextField v-model="e.when" label="When" hint="backstory, opening, or a relative time" />
      </div>
      <TextField v-model="e.where" label="Where" />
      <TextField v-model="e.description" label="What" :rows="2" />
      <div class="row-half">
        <LinesField v-model="e.actor_ids" label="Actors" hint="character ids, one per line" />
        <LinesField v-model="e.witness_ids" label="Witnesses" hint="character ids, one per line" />
      </div>
      <div class="edit-actions">
        <label class="inline"
          >Source
          <select v-model="e.provenance">
            <option value="card">card</option>
            <option value="derived">derived</option>
          </select>
        </label>
        <button type="button" class="secondary" @click="s.events.splice(i, 1)">Remove event</button>
      </div>
    </div>
    <button type="button" class="secondary" @click="add">+ Event</button>
  </template>
  <div v-else class="empty">
    The seed events are step 2's, per player and opening: Prepare the card for a player, then edit them with
    that preparation shown.
  </div>
</template>
