<script setup lang="ts">
// A character's avatar: the card's image for the card's character, the player's portrait for the player (when the
// game has one), a coloured initial for everyone else.
import { computed } from "vue";

import { hue } from "@/lib/game";
import { useGameStore } from "@/stores/game";

const props = defineProps<{ id: string; size?: "tiny" }>();
const game = useGameStore();
const image = computed(() => {
  if (props.id === "player") {
    return game.id && game.playerPortrait ? `/api/games/${encodeURIComponent(game.id)}/portrait` : null;
  }
  return game.base && game.cardCharacter === props.id
    ? `/api/cards/${encodeURIComponent(game.base.card_id)}/avatar`
    : null;
});
</script>

<template>
  <img v-if="image" class="avatar npc-avatar" :class="size" :src="image" alt="" />
  <div v-else class="avatar npc-avatar initial" :class="size" :style="{ '--h': hue(id) }">
    {{ game.nameOf(id).slice(0, 1) }}
  </div>
</template>
