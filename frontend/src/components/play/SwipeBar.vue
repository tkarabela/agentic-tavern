<script setup lang="ts">
// Under the latest turn: its variants (swipes: each a full re-run of the turn from its pre-turn state) and a
// reroll; while the story has no opening, a retry instead.
import { useGameStore } from "@/stores/game";

const game = useGameStore();
</script>

<template>
  <template v-if="game.world && !game.busy">
    <div v-if="game.openingMissing" class="swipe-bar">
      <button
        type="button"
        class="link-btn"
        title="Start the story over and write its opening again (e.g. after fixing the model settings)"
        @click="game.retryStart()"
      >
        ↻ Retry the opening
      </button>
    </div>
    <div v-else-if="game.world.turn >= 1" class="swipe-bar">
      <template v-if="game.world.swipe_count > 1">
        <button
          type="button"
          class="link-btn"
          :disabled="game.world.swipe_index <= 0"
          title="previous variant"
          @click="game.swipe(game.world.swipe_index - 1)"
        >
          ‹
        </button>
        <span class="muted">{{ game.world.swipe_index + 1 }}/{{ game.world.swipe_count }}</span>
        <button
          type="button"
          class="link-btn"
          :disabled="game.world.swipe_index >= game.world.swipe_count - 1"
          title="next variant"
          @click="game.swipe(game.world.swipe_index + 1)"
        >
          ›
        </button>
      </template>
      <button
        type="button"
        class="link-btn"
        :title="
          game.isChat
            ? `Write the reply to turn ${String(game.world.turn)} again. The current reply stays available as a variant.`
            : `Run turn ${String(game.world.turn)} again from scratch: new NPC reactions and outcomes. The current outcome stays available as a variant.`
        "
        @click="game.reroll()"
      >
        ↻ reroll turn {{ game.world.turn }}
      </button>
    </div>
  </template>
</template>
