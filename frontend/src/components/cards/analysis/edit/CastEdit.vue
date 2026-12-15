<script setup lang="ts">
// TASK-117.3: the Cast tab, editing: each character's record of step 1 as a form of its fields.
import { computed } from "vue";

import { newCharacter } from "@/lib/analysisEdit";
import { useAnalysisEditStore } from "@/stores/analysisEdit";

import KnowledgeRows from "./KnowledgeRows.vue";
import LinesField from "./LinesField.vue";
import TextField from "./TextField.vue";

const edit = useAnalysisEditStore();
const characters = computed(() => (edit.step === 1 ? (edit.draft?.characters ?? null) : null));

function add(): void {
  const list = characters.value;
  if (list)
    list.push(
      newCharacter(
        edit.cardId,
        list.map((c) => c.id),
      ),
    );
}
</script>

<template>
  <div v-if="characters" class="grid">
    <div v-for="(c, i) in characters" :key="i" class="box character-edit">
      <div class="row-half">
        <TextField v-model="c.name" label="Name" />
        <TextField v-model="c.id" label="Id" hint="how the prompts name them" />
      </div>
      <label class="field"
        >Role
        <select v-model="c.role">
          <option value="primary">primary</option>
          <option value="secondary">secondary</option>
          <option value="mentioned">mentioned</option>
        </select>
      </label>
      <TextField v-model="c.summary" label="Summary" :rows="2" />
      <TextField v-model="c.appearance" label="Appearance" :rows="2" />
      <LinesField v-model="c.traits" label="Traits" />
      <TextField v-model="c.backstory" label="Backstory" :rows="4" />
      <h4>Goals</h4>
      <LinesField v-model="c.goals.immediate" label="Immediate" />
      <LinesField v-model="c.goals.long_term" label="Long-term" />
      <LinesField v-model="c.fears" label="Fears / wounds" />
      <LinesField v-model="c.secrets" label="Secrets" hint="one per line; hidden from others" />
      <KnowledgeRows v-model="c.knowledge" label="Knows" />
      <LinesField v-model="c.knowledge_limits" label="Does not know" />
      <h4>Voice</h4>
      <LinesField v-model="c.voice.speech_patterns" label="Patterns" />
      <TextField v-model="c.voice.vocabulary" label="Vocabulary" :rows="2" />
      <LinesField v-model="c.voice.sample_lines" label="Sample lines" />
      <h4>Relationships</h4>
      <div v-for="(r, j) in c.relationships" :key="j" class="edit-row relationship-row">
        <input v-model="r.target" placeholder="who" :aria-label="`Relationship ${String(j + 1)}`" />
        <input v-model="r.stance" placeholder="how they feel" aria-label="Stance" />
        <input v-model="r.notes" placeholder="notes" aria-label="Notes" />
        <button type="button" class="secondary" title="Remove" @click="c.relationships.splice(j, 1)">
          ✕
        </button>
      </div>
      <button
        type="button"
        class="secondary small-btn"
        @click="c.relationships.push({ target: '', stance: '', notes: '' })"
      >
        + Relationship
      </button>
      <LinesField v-model="c.boundaries" label="Portrayal boundaries" />
      <button type="button" class="secondary" @click="characters.splice(i, 1)">Remove {{ c.name }}</button>
    </div>
    <div class="box">
      <button type="button" class="secondary" @click="add">+ Character</button>
      <p class="hint">
        A new character is in every game of the card from its next preparation. How each one stands toward the
        player is step 2's (the Player tab of a prepared view).
      </p>
    </div>
  </div>
  <div v-else class="empty">
    The characters' records are step 1, the same for every player: edit them with
    <b>Step 1: the card alone</b> shown.
  </div>
</template>
