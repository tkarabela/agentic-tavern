<script setup lang="ts">
// The plan for a passage without a player turn: the opening, a chapter's opening, the epilogue.
import type { StepOf } from "@/api/types";

import BeatSheetView from "../BeatSheetView.vue";
import NpcUpdates from "./NpcUpdates.vue";

defineProps<{ data: StepOf<"opening"> }>();
</script>

<template>
  <!-- 0.1.0 openings had no beat sheet -->
  <template v-if="data.beat_sheet.moments.length || data.beat_sheet.outcome">
    <h4>Beat sheet</h4>
    <BeatSheetView :sheet="data.beat_sheet" />
  </template>
  <h4>NPC updates</h4>
  <NpcUpdates :updates="data.npc_updates" />
</template>
