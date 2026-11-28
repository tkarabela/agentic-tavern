<script setup lang="ts">
// TASK-051: the entity registry (TASK-035, TASK-037, TASK-044): every place as a tree, with its ways, things and
// the people last seen there; then what is carried, the things in no place, the factions and the merged ids.
import { computed } from "vue";

import type { Entity, GameWorld } from "@/api/types";
import ChipList from "@/components/common/ChipList.vue";
import KvRow from "@/components/common/KvRow.vue";
import PlainList from "@/components/common/PlainList.vue";
import { entityName, itemLabel, placeChain, placeTree } from "@/lib/game";
import { useGameStore } from "@/stores/game";

import BriefingBox from "./BriefingBox.vue";

const props = defineProps<{ world: GameWorld }>();
const game = useGameStore();

const tree = computed(() => placeTree(props.world.entities));
const here = computed(() => props.world.scene.place_id);
/** The scene's place and the places it is in: open by default. */
const openIds = computed(
  () => new Set([here.value, ...placeChain(props.world.entities, here.value).map((p) => p.id)]),
);
const byId = computed(() => new Map(props.world.entities.map((e) => [e.id, e])));
const inPlace = computed(() => {
  const s = new Set<string>();
  for (const e of props.world.entities) for (const t of e.thing_ids) s.add(t);
  return s;
});
const carried = computed(() => new Set(props.world.inventory.map((i) => i.id)));
const loose = computed(() =>
  props.world.entities.filter(
    (e) => e.kind === "item" && !inPlace.value.has(e.id) && !carried.value.has(e.id),
  ),
);
const factions = computed(() => props.world.entities.filter((e) => e.kind === "faction"));
const merges = computed(() =>
  Object.entries(props.world.entity_merges).map(
    ([old, now]) => `${old} → ${now} (${entityName(props.world, now)})`,
  ),
);

const label = (id: string): string => `[${id}] ${entityName(props.world, id)}`;
const thing = (id: string): string => {
  const t = byId.value.get(id);
  return t ? `[${t.id}] ${t.name}` : `[${id}] (not in the registry)`;
};
const people = (pid: string): string[] => {
  const present = new Set(props.world.scene.present_character_ids);
  return Object.entries(props.world.last_seen)
    .filter(([, p]) => p === pid)
    .map(([cid]) => game.nameOf(cid) + (pid === here.value && !present.has(cid) ? " (left here)" : ""));
};
const parts = (pid: string): string[] =>
  props.world.entities.filter((e) => e.kind === "place" && e.parent_id === pid).map((e) => label(e.id));
const visits = (p: Entity): string =>
  p.visited_turn < 0
    ? "never"
    : `last at T${String(p.visited_turn)}` +
      (p.previous_visit >= 0 ? `, the stay before at T${String(p.previous_visit)}` : "");
</script>

<template>
  <p class="muted">
    {{ tree.length }} places · {{ world.entities.filter((e) => e.kind === "item").length }} things ·
    {{ factions.length }} factions. The scene is in <b>{{ here ? label(here) : world.scene.location }}</b
    >.
  </p>
  <p v-if="!tree.length" class="muted">This game keeps no places (a save from before TASK-035).</p>
  <details
    v-for="{ place: p, depth } in tree"
    :key="p.id"
    class="box place"
    :style="{ marginLeft: `${String(depth * 14)}px` }"
    :open="openIds.has(p.id)"
  >
    <summary>
      <b>{{ `${p.name} ` }}</b>
      <span class="chip inferred">{{ p.id }}</span
      >{{ " " }}
      <span v-if="p.id === here" class="chip st-landed">here</span>
      <span v-if="p.thing_ids.length" class="chip" title="things in it">{{ p.thing_ids.length }} things</span>
      <span v-if="p.source !== 'play'" class="chip inferred" :title="`from ${p.source}`">{{ p.source }}</span>
    </summary>
    <dl class="kv">
      <KvRow v-if="p.aliases.length" label="Also" :text="p.aliases.join('; ')" />
      <KvRow v-if="p.description" label="About" :text="p.description" />
      <KvRow v-if="p.note" label="Note"
        ><span class="secret nl">{{ p.note }}</span></KvRow
      >
      <KvRow v-if="p.parent_id" label="Part of" :text="label(p.parent_id)" />
      <KvRow v-if="parts(p.id).length" label="Inside"><ChipList :items="parts(p.id)" /></KvRow>
      <KvRow label="Ways">
        <template v-if="p.links.length">
          <div v-for="lk in p.links" :key="lk.to">
            {{ label(lk.to) }}{{ lk.how ? ` by ${lk.how}` : "" }}
            <span
              v-if="lk.state !== 'open'"
              class="chip"
              :class="lk.state === 'blocked' ? 'st-blocked' : 'inferred'"
              >{{ lk.state }}</span
            >
          </div>
        </template>
        <span v-else class="muted">—</span>
      </KvRow>
      <KvRow label="Things"><ChipList :items="p.thing_ids.map(thing)" /></KvRow>
      <KvRow v-if="people(p.id).length" label="Last seen here"><ChipList :items="people(p.id)" /></KvRow>
      <KvRow label="Visited" :text="visits(p)" />
      <KvRow label="Named" :text="`T${String(p.first_turn)} – T${String(p.last_turn)}`" />
    </dl>
  </details>
  <div class="box">
    <h3>{{ world.player.name }} carries</h3>
    <PlainList :items="world.inventory.map((i) => `[${i.id || '?'}] ${itemLabel(i)}`)" />
  </div>
  <div v-if="loose.length" class="box">
    <h3>Things in no place</h3>
    <PlainList :items="loose.map((t) => `[${t.id}] ${t.name} — ${t.gone || 'not placed'}`)" />
  </div>
  <div v-if="factions.length" class="box">
    <h3>Factions</h3>
    <dl class="kv">
      <KvRow
        v-for="f in factions"
        :key="f.id"
        :label="`[${f.id}] ${f.name}`"
        :text="
          [f.description, f.aliases.length ? `also ${f.aliases.join('; ')}` : ''].filter(Boolean).join(' · ')
        "
      />
    </dl>
  </div>
  <div v-if="merges.length" class="box">
    <h3>Merged ids</h3>
    <PlainList :items="merges" />
  </div>
  <BriefingBox :keys="['place', 'layout']" />
</template>

<style scoped>
.place {
  margin-bottom: 6px;
}
</style>
