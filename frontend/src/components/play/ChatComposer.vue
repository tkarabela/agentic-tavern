<script setup lang="ts">
import { computed, nextTick, onMounted, ref, watch } from "vue";

import { call, client } from "@/api/client";
import type { CommandInfo } from "@/api/types";
import { isCommand, matchingCommands } from "@/lib/commands";
import { useGameStore } from "@/stores/game";

const game = useGameStore();
const text = ref("");
const box = ref<HTMLTextAreaElement>();

/** TASK-116.1: the slash commands of a staged game, offered while the line's first word is being typed. */
const commands = ref<CommandInfo[]>([]);
onMounted(async () => {
  try {
    commands.value = await call(client.GET("/api/games/commands"));
  } catch {
    // no list: a command still works when typed in full
  }
});
const offered = computed(() => (game.isChat ? [] : matchingCommands(commands.value, text.value)));

async function pick(c: CommandInfo): Promise<void> {
  text.value = c.arg ? `/${c.name} ` : `/${c.name}`;
  await nextTick();
  box.value?.focus();
}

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
  if (await (isCommand(t) ? game.command(t) : game.send(t))) text.value = "";
}

function onKey(ev: KeyboardEvent): void {
  const first = offered.value[0];
  if (ev.key === "Tab" && first) {
    ev.preventDefault();
    void pick(first);
    return;
  }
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
          : 'What do you do or say? (Enter to send, Shift+Enter for a new line, ((…)) for out-of-character, e.g. ((skip to the morning)), / for commands)'
      "
      @keydown="onKey"
    ></textarea>
    <ul v-if="offered.length" class="commands" aria-label="Commands">
      <li v-for="c in offered" :key="c.name">
        <button type="button" class="link" @click="pick(c)">
          <code>/{{ c.name }}</code
          ><span v-if="c.arg" class="muted">&nbsp;{{ c.arg }}</span>
        </button>
        <span class="muted"> — {{ c.help }}</span>
      </li>
    </ul>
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

<style scoped>
.composer {
  flex-wrap: wrap;
}
.commands {
  flex-basis: 100%;
  order: -1;
  margin: 0 0 0.4rem;
  padding: 0.4rem 0.6rem;
  list-style: none;
  border: 1px solid var(--border);
  border-radius: 4px;
  font-size: 0.9em;
}
.commands li {
  display: flex;
  gap: 0.4em;
  align-items: baseline;
  text-align: left;
}
.commands button.link {
  flex: none;
  width: auto;
  padding: 0;
  border: none;
  background: none;
  color: var(--accent);
  cursor: pointer;
}
</style>
