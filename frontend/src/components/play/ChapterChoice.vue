<script setup lang="ts">
import { useGameStore } from "@/stores/game";

const game = useGameStore();
</script>

<template>
  <div v-if="game.world?.arc_state === 'ended'" class="choice">
    <span>The story has ended. Undo to step back into it.</span>
  </div>
  <div v-else-if="game.world?.arc_state === 'awaiting_choice' && !game.busy" class="choice">
    <span>
      <b>Chapter {{ game.world.chapter }} is complete.</b>
      How should the story go on?
    </span>
    <button type="button" class="secondary" @click="game.choose('end')">Epilogue &amp; end</button>
    <button type="button" @click="game.choose('continue')">Continue story</button>
  </div>
</template>
