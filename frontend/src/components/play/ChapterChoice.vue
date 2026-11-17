<script setup lang="ts">
import { computed } from "vue";

import { useGameStore } from "@/stores/game";

const game = useGameStore();
// the finale's climax is settled and the scene plays on: the chapter's end is the player's to take
const offered = computed(
  () => game.world?.arc_state === "finale" && game.world.finale_staged && game.world.climax_resolved_turn > 0,
);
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
  <div v-else-if="offered && !game.busy" class="choice offer">
    <span>
      <b>The chapter's question is settled.</b>
      Play on in this scene for as long as you like, or end the chapter here. Leaving the scene or letting
      time pass also ends it.
    </span>
    <button type="button" class="secondary" @click="game.choose('end')">Epilogue &amp; end</button>
    <button type="button" class="secondary" @click="game.choose('continue')">Next chapter</button>
  </div>
</template>
