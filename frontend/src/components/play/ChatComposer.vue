<script setup lang="ts">
import { computed, nextTick, ref, watch } from "vue";

import { useGameStore } from "@/stores/game";

const game = useGameStore();
const text = ref("");
const box = ref<HTMLTextAreaElement>();

const closed = computed(
  () => game.world?.arc_state === "awaiting_choice" || game.world?.arc_state === "ended",
);
const canSend = computed(() => !!game.world && !game.busy && !closed.value && !game.openingMissing);

/** Undo hands back the message it rolled back: into the box, in front of anything already typed. */
watch(
  () => game.draft,
  async (draft) => {
    if (draft === null) return;
    game.draft = null;
    text.value = text.value.trim() ? `${draft}\n\n${text.value}` : draft;
    await nextTick();
    box.value?.focus();
  },
);

async function send(): Promise<void> {
  const t = text.value.trim();
  if (!t || !canSend.value) return;
  if (await game.send(t)) text.value = "";
}

function onKey(ev: KeyboardEvent): void {
  if (ev.key === "Enter" && !ev.shiftKey) {
    ev.preventDefault();
    void send();
  }
}
</script>

<template>
  <form class="composer" autocomplete="off" @submit.prevent="send">
    <textarea
      ref="box"
      v-model="text"
      rows="2"
      :disabled="closed"
      :placeholder="
        game.isChat
          ? 'What do you do or say? (Enter to send, Shift+Enter for a new line)'
          : 'What do you do or say? (Enter to send, Shift+Enter for a new line, ((…)) for out-of-character, e.g. ((Finish this chapter.)) or ((skip to the morning)))'
      "
      @keydown="onKey"
    ></textarea>
    <div class="composer-buttons">
      <button type="submit" :disabled="!canSend">Send</button>
      <button
        type="button"
        class="secondary"
        title="Roll back the last turn"
        :disabled="!game.world || game.busy || game.world.turn < 1"
        @click="game.undo()"
      >
        Undo
      </button>
    </div>
  </form>
</template>
