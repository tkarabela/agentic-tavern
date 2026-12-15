<script setup lang="ts">
// TASK-117.3: the JSON tab, editing: the step's part as JSON, the way to every field the forms do not show. It is
// checked by the same save; text that does not parse holds the save until it does.
import { ref, watch } from "vue";

import { editPayload } from "@/lib/analysisEdit";
import { useAnalysisEditStore } from "@/stores/analysisEdit";

const edit = useAnalysisEditStore();
const text = ref(edit.draft ? JSON.stringify(editPayload(edit.draft, edit.step), null, 2) : "");
watch(text, (t) => {
  edit.setJson(t);
});
</script>

<template>
  <p class="hint">
    {{
      edit.step === 1
        ? "Step 1: the card's analysis (with its calendar, layout and gauges) and the characters' records."
        : "Step 2: the player's integration, the opening scene, the threads, the arc and the seed events."
    }}
    Saved with Save, checked as the forms are.
  </p>
  <textarea v-model="text" class="mono json-edit" rows="30" spellcheck="false" aria-label="JSON"></textarea>
</template>
