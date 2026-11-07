<script setup lang="ts">
import { computed } from "vue";

import type { StepOf } from "@/api/types";
import KvRow from "@/components/common/KvRow.vue";
import PlainList from "@/components/common/PlainList.vue";
import { sceneUpdateLines } from "@/lib/game";
import { useGameStore } from "@/stores/game";

import BeatSheetView from "../BeatSheetView.vue";
import EventsTable from "../EventsTable.vue";
import StatusChip from "../StatusChip.vue";
import NpcUpdates from "./NpcUpdates.vue";

const props = defineProps<{ data: StepOf<"adjudicator"> }>();
const game = useGameStore();
const scene = computed(() => [
  ...sceneUpdateLines(props.data.scene_update, game.nameOf),
  ...props.data.objects_added.map((o) => `+ ${o}`),
  ...props.data.objects_removed.map((o) => `− ${o}`),
]);
</script>

<template>
  <dl class="kv">
    <KvRow label="Beat status">
      <StatusChip :status="data.beat_status" />{{ " " }}
      <template v-if="data.story_moved_recorded">
        <span v-if="data.story_moved" class="chip">story moved</span>
        <span v-else class="chip inferred">idle turn</span>
      </template>
    </KvRow>
    <KvRow label="Turn summary" :text="data.turn_summary" />
  </dl>
  <h4>Beat sheet (for the writer)</h4>
  <BeatSheetView :sheet="data.beat_sheet" />
  <h4>Accepted events</h4>
  <EventsTable :events="data.accepted_events" />
  <h4>Rejected</h4>
  <PlainList :items="data.rejected.map((r) => `${game.nameOf(r.source)}: ${r.proposal} — ${r.reason}`)" />
  <dl class="kv">
    <KvRow label="Scene"><PlainList :items="scene" /></KvRow>
    <KvRow label="Threads">
      <PlainList :items="data.thread_updates.map((t) => `${t.thread_id} → ${t.status} ${t.note}`)" />
    </KvRow>
    <KvRow label="Milestones">
      <PlainList :items="data.milestone_updates.map((m) => `${m.milestone_id} → ${m.status} ${m.note}`)" />
    </KvRow>
    <KvRow label="NPCs"><NpcUpdates :updates="data.npc_updates" /></KvRow>
    <KvRow label="Scene closed" :text="data.scene_closed ? data.scene_summary : ''" />
  </dl>
</template>
