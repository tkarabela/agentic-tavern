<script setup lang="ts">
import { computed } from "vue";

import type { GameWorld } from "@/api/types";
import ChipList from "@/components/common/ChipList.vue";
import KvRow from "@/components/common/KvRow.vue";
import PlainList from "@/components/common/PlainList.vue";
import { itemLabel } from "@/lib/game";

import NameChips from "../NameChips.vue";
import StatusChip from "../StatusChip.vue";

const props = defineProps<{ world: GameWorld }>();
const thisScene = computed(() =>
  Object.entries(props.world.turn_summaries)
    .filter(([t]) => Number(t) > props.world.scene_start_turn)
    .map(([t, s]) => `turn ${t}: ${s}`),
);
</script>

<template>
  <div class="box">
    <dl class="kv">
      <KvRow label="Location" :text="world.scene.location" />
      <KvRow label="Time" :text="world.scene.time" />
      <KvRow label="Atmosphere" :text="world.scene.atmosphere" />
      <KvRow label="Present"><NameChips :ids="world.scene.present_character_ids" /></KvRow>
      <KvRow label="Here"><ChipList :items="world.scene.notable_objects" /></KvRow>
      <KvRow :label="`${world.player.name} carries`">
        <ChipList :items="world.inventory.map(itemLabel)" />
      </KvRow>
      <KvRow label="Scene goal">
        <span class="secret nl">{{ world.scene.scene_goal }}</span>
      </KvRow>
      <KvRow label="Current beat">
        <template v-if="world.current_beat">
          <span class="chip">{{ world.current_beat.kind }}</span
          >{{ " " }}
          <span class="chip" :class="`pressure-${world.current_beat.pressure}`">{{
            world.current_beat.pressure
          }}</span
          >{{ " " }}
          <StatusChip :status="world.beat_status" />
          {{ " " }}<span class="nl">{{ world.current_beat.description }}</span>
        </template>
        <span v-else class="muted">—</span>
      </KvRow>
      <KvRow v-if="world.ooc_notes.length" label="OOC wishes"><PlainList :items="world.ooc_notes" /></KvRow>
      <KvRow v-if="world.ooc_scene_notes.length" label="OOC (this scene)"
        ><PlainList :items="world.ooc_scene_notes"
      /></KvRow>
    </dl>
  </div>
  <div class="box">
    <h3>This scene</h3>
    <PlainList :items="thisScene" />
  </div>
  <div class="box">
    <h3>Earlier scenes</h3>
    <PlainList :items="world.scene_summaries.map((s, i) => `Scene ${String(i + 1)}: ${s}`)" />
  </div>
  <div v-if="world.avoid_phrases.length" class="box">
    <h3>Writer: avoid repeating</h3>
    <ChipList :items="world.avoid_phrases" />
  </div>
</template>
