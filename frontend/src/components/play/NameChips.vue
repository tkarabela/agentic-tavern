<script setup lang="ts">
import ChipList from "@/components/common/ChipList.vue";
import { useGameStore } from "@/stores/game";

defineProps<{ ids: readonly string[] }>();
const game = useGameStore();
</script>

<template>
  <ChipList :items="ids.map(game.nameOf)" />
</template>
