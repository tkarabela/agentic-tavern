<script setup lang="ts">
// A chat game's message (TASK-047.8): shown as text, with an edit button that turns it into a text box.
import { ref } from "vue";

import MarkdownText from "@/components/common/MarkdownText.vue";
import { useGameStore } from "@/stores/game";

const props = defineProps<{ entryId: number; text: string }>();
const game = useGameStore();
const editing = ref(false);
const draft = ref("");

function start(): void {
  draft.value = props.text;
  editing.value = true;
}

async function save(): Promise<void> {
  if (await game.edit(props.entryId, draft.value)) editing.value = false;
}
</script>

<template>
  <div v-if="editing" class="edit-box">
    <textarea v-model="draft" rows="6" aria-label="Edit the message" />
    <div class="edit-actions">
      <button type="button" class="small-btn" :disabled="!draft.trim() || game.busy" @click="save">
        Save
      </button>
      <button type="button" class="secondary small-btn" @click="editing = false">Cancel</button>
    </div>
  </div>
  <template v-else>
    <MarkdownText :text="text" />
    <button
      v-if="!game.busy"
      type="button"
      class="link-btn edit-btn"
      title="Edit this message: later turns are built on the new text"
      @click="start"
    >
      ✎ edit
    </button>
  </template>
</template>
