<script setup lang="ts">
// TASK-117.3: the Overview tab, editing: step 1's analysis of the card, or step 2's opening scene.
import { computed } from "vue";

import { useAnalysisEditStore } from "@/stores/analysisEdit";

import LinesField from "./LinesField.vue";
import NamedRows from "./NamedRows.vue";
import TextField from "./TextField.vue";

const edit = useAnalysisEditStore();
const a = computed(() => (edit.step === 1 ? (edit.draft?.analysis ?? null) : null));
const scene = computed(() => (edit.step === 2 ? (edit.draft?.scene ?? null) : null));
</script>

<template>
  <div v-if="a" class="grid">
    <div class="box">
      <h3>Card</h3>
      <label class="field"
        >Kind
        <select v-model="a.card_kind">
          <option value="single_character">single_character</option>
          <option value="multi_character">multi_character</option>
          <option value="scenario_narrator">scenario_narrator</option>
        </select>
      </label>
      <TextField v-model="a.implied_player_role" label="Implied player role" :rows="2" />
      <TextField v-model="a.opening_situation" label="Opening situation" :rows="4" />
      <h4>Cast found in card</h4>
      <div v-for="(c, i) in a.cast" :key="i" class="edit-row cast-row">
        <input v-model="c.name" placeholder="name" :aria-label="`Cast ${String(i + 1)} name`" />
        <select v-model="c.role" aria-label="Role">
          <option value="primary">primary</option>
          <option value="secondary">secondary</option>
          <option value="mentioned">mentioned</option>
        </select>
        <input v-model="c.summary" placeholder="summary" aria-label="Summary" />
        <button type="button" class="secondary" title="Remove" @click="a.cast.splice(i, 1)">✕</button>
      </div>
      <button
        type="button"
        class="secondary small-btn"
        @click="a.cast.push({ name: '', role: 'secondary', summary: '' })"
      >
        + Cast
      </button>
      <p class="hint">A character's record is in the Cast tab: add one there for someone new to the cast.</p>
    </div>

    <div class="box">
      <h3>Setting</h3>
      <TextField v-model="a.setting.name" label="Name" />
      <div class="row-half">
        <TextField v-model="a.setting.genre" label="Genre" />
        <TextField v-model="a.setting.era" label="Era" />
      </div>
      <TextField v-model="a.setting.tone" label="Tone" />
      <TextField v-model="a.setting.summary" label="Summary" :rows="4" />
      <LinesField v-model="a.setting.world_rules" label="World rules" />
    </div>

    <div class="box">
      <h3>Canon facts</h3>
      <LinesField v-model="a.canon_facts" label="Facts the card establishes" />
    </div>

    <div class="box">
      <h3>Style directives (OOC, kept out of fiction)</h3>
      <LinesField v-model="a.style_directives" label="Directives" />
      <LinesField v-model="a.content_notes" label="Content notes" />
    </div>

    <div class="box">
      <h3>Named in the card</h3>
      <NamedRows v-model="a.places" label="Places" />
      <NamedRows v-model="a.things" label="Things" />
      <NamedRows v-model="a.factions" label="Factions" />
      <p class="hint">The calendar, the layout and the gauges are in the JSON tab.</p>
    </div>
  </div>

  <div v-else-if="scene" class="grid">
    <div class="box">
      <h3>Opening scene snapshot</h3>
      <TextField v-model="scene.location" label="Location" />
      <TextField v-model="scene.time" label="Time" />
      <TextField v-model="scene.atmosphere" label="Atmosphere" :rows="2" />
      <LinesField
        v-model="scene.present_character_ids"
        label="Present"
        hint="character ids, one per line; player for the player"
      />
      <LinesField v-model="scene.notable_objects" label="Objects" />
      <LinesField v-model="scene.active_thread_ids" label="Active threads" hint="thread ids, one per line" />
      <TextField v-model="scene.scene_goal" label="Scene goal" :rows="2" />
    </div>
    <div class="box">
      <h3>Step 1</h3>
      <p class="muted">
        The card's analysis and its characters are step 1, the same for every player: edit them with
        <b>Step 1: the card alone</b> shown. The threads are in the Director arc tab.
      </p>
    </div>
  </div>
</template>
