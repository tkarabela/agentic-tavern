<script setup lang="ts">
import { computed } from "vue";

import type { StepOf } from "@/api/types";
import PlainList from "@/components/common/PlainList.vue";
import { useGameStore } from "@/stores/game";

const props = defineProps<{ updates: StepOf<"adjudicator">["npc_updates"] }>();
const game = useGameStore();
const lines = computed(() =>
  props.updates.map(
    (u) =>
      `${game.nameOf(u.character_id)}: ${u.mood}${u.stance_toward_player ? ` — ${u.stance_toward_player}` : ""}`,
  ),
);
</script>

<template>
  <PlainList :items="lines" />
</template>
