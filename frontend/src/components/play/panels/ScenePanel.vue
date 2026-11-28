<script setup lang="ts">
import { computed } from "vue";

import type { GameWorld } from "@/api/types";
import ChipList from "@/components/common/ChipList.vue";
import KvRow from "@/components/common/KvRow.vue";
import PlainList from "@/components/common/PlainList.vue";
import { entityName, itemLabel, placeChain } from "@/lib/game";
import { useGameStore } from "@/stores/game";

import NameChips from "../NameChips.vue";
import StatusChip from "../StatusChip.vue";

const props = defineProps<{ world: GameWorld }>();
const game = useGameStore();
const thisScene = computed(() =>
  Object.entries(props.world.turn_summaries)
    .filter(([t]) => Number(t) > props.world.scene_start_turn)
    .map(([t, s]) => `turn ${t}: ${s}`),
);

// TASK-051: the scene's place from the registry (TASK-035, TASK-037)
const place = computed(() => props.world.entities.find((e) => e.id === props.world.scene.place_id));
const within = computed(() =>
  placeChain(props.world.entities, props.world.scene.place_id)
    .map((p) => p.name)
    .reverse()
    .join(", in "),
);
const ways = computed(() =>
  (place.value?.links ?? []).map(
    (lk) =>
      `${entityName(props.world, lk.to)}${lk.how ? ` by ${lk.how}` : ""}${lk.state === "open" ? "" : ` (${lk.state})`}`,
  ),
);
const things = computed(() =>
  place.value
    ? place.value.thing_ids.map((id) => `[${id}] ${entityName(props.world, id)}`)
    : props.world.scene.notable_objects,
);
const leftHere = computed(() => {
  const present = new Set(props.world.scene.present_character_ids);
  return Object.entries(props.world.last_seen)
    .filter(([cid, pid]) => pid === props.world.scene.place_id && !present.has(cid))
    .map(([cid]) => game.nameOf(cid));
});
const clock = computed(() => game.readout?.clock);
const gauges = computed(() =>
  (game.readout?.gauges ?? []).map((g) => {
    const d = props.world.gauges?.defs.find((x) => x.id === g.id);
    const state = g.floor_open ? " · at its floor, to be played" : g.at_floor ? " · at its floor" : "";
    return `${d?.label ?? g.id} ${g.shown}${state}${g.in_force ? ` — ${g.in_force.direction}` : ""}`;
  }),
);
const pending = computed(() =>
  props.world.pending_acts.map(
    (a) => `${a.kind}: ${a.act}${a.condition ? ` (${a.condition})` : ""} · T${String(a.turn)}`,
  ),
);
</script>

<template>
  <div class="box">
    <dl class="kv">
      <KvRow label="Location">
        {{ world.scene.location }}
        <span v-if="world.scene.place_id" class="chip inferred">{{ world.scene.place_id }}</span>
        <div v-if="within" class="muted">in {{ within }}</div>
      </KvRow>
      <KvRow label="Time">
        {{ world.scene.time }}
        <div v-if="clock" class="muted">
          day {{ clock.day + 1 }}{{ clock.day_name ? ` (${clock.day_name})` : "" }}, {{ clock.time }}
        </div>
      </KvRow>
      <KvRow label="Atmosphere" :text="world.scene.atmosphere" />
      <KvRow label="Present"><NameChips :ids="world.scene.present_character_ids" /></KvRow>
      <KvRow v-if="leftHere.length" label="Left here"><ChipList :items="leftHere" /></KvRow>
      <KvRow label="Here"><ChipList :items="things" /></KvRow>
      <KvRow v-if="place" label="Ways"><ChipList :items="ways" /></KvRow>
      <KvRow :label="`${world.player.name} carries`">
        <ChipList :items="world.inventory.map((i) => `${i.id ? `[${i.id}] ` : ''}${itemLabel(i)}`)" />
      </KvRow>
      <KvRow v-if="gauges.length" label="Gauges"><PlainList :items="gauges" /></KvRow>
      <KvRow v-if="world.pending_acts.length" label="Pending acts"><PlainList :items="pending" /></KvRow>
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
          <span class="muted"> · chosen T{{ world.beat_turn }}</span>
        </template>
        <span v-else class="muted">—</span>
      </KvRow>
      <KvRow v-if="world.ooc_notes.length" label="OOC wishes"><PlainList :items="world.ooc_notes" /></KvRow>
      <KvRow v-if="world.ooc_scene_notes.length" label="OOC (this scene)"
        ><PlainList :items="world.ooc_scene_notes"
      /></KvRow>
      <KvRow
        v-if="world.ooc_hold"
        label="OOC hold"
        :text="`${world.ooc_hold} (T${String(world.ooc_hold_turn)})`"
      />
      <KvRow v-if="world.pending_ooc" label="Pending OOC" :text="world.pending_ooc" />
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
