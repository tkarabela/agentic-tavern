<script setup lang="ts">
import type { EntryView } from "@/api/types";
import MarkdownText from "@/components/common/MarkdownText.vue";
import { useGameStore } from "@/stores/game";

import CharAvatar from "./CharAvatar.vue";
import EditableText from "./EditableText.vue";
import StepRow from "./StepRow.vue";

defineProps<{ entry: EntryView }>();
const game = useGameStore();
</script>

<template>
  <div v-if="entry.kind === 'player'" class="msg player">
    <div class="meta speaker">
      <CharAvatar id="player" size="tiny" />{{ game.nameOf("player") }} · turn {{ entry.turn }}
    </div>
    <div v-if="game.isChat" class="bubble"><EditableText :entry-id="entry.id" :text="entry.text" /></div>
    <MarkdownText v-else class="bubble" :text="entry.text" />
  </div>
  <div v-else-if="entry.kind === 'prose'" class="msg prose" :class="{ streaming: entry.streaming }">
    <div class="meta speakers">
      <span v-for="id in entry.speaker_ids" :key="id" class="speaker">
        <CharAvatar :id="id" size="tiny" />{{ game.nameOf(id) }}
      </span>
      <button
        v-if="!entry.streaming && !game.busy && game.forkTurns.includes(entry.turn)"
        type="button"
        class="link-btn fork-btn"
        :title="`Copy the game as it stands after turn ${String(entry.turn)} into a new game`"
        @click="game.fork(entry.turn)"
      >
        ⑂ fork
      </button>
    </div>
    <div class="bubble">
      <EditableText
        v-if="entry.text && game.isChat && !entry.streaming"
        :entry-id="entry.id"
        :text="entry.text"
      />
      <MarkdownText v-else-if="entry.text" :text="entry.text" />
      <p v-else class="muted">…</p>
      <span v-if="entry.streaming" class="caret">▍</span>
    </div>
  </div>
  <div v-else-if="entry.kind === 'chapter'" class="chapter-divider">
    <span>{{ entry.text }}</span>
  </div>
  <div v-else-if="entry.kind === 'system'" class="msg system nl">{{ entry.text }}</div>
  <StepRow v-else-if="entry.step" :step="entry.step" :entry-id="entry.id" />
</template>
