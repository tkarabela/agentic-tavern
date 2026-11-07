<script setup lang="ts">
import { computed } from "vue";

import type { GameWorld } from "@/api/types";
import ChipList from "@/components/common/ChipList.vue";
import KvRow from "@/components/common/KvRow.vue";
import PlainList from "@/components/common/PlainList.vue";
import { recentBeats } from "@/lib/game";

import StatusChip from "../StatusChip.vue";

const props = defineProps<{ world: GameWorld }>();
const pacing = computed(() => {
  const w = props.world;
  return (
    `${String(w.turn - w.scene_start_turn)} turns in scene · ${String(w.turn - w.last_advance_turn)} since anything ` +
    `consequential · ${String(w.turn - w.last_arc_turn)} since the arc moved`
  );
});
</script>

<template>
  <div class="box">
    <dl class="kv">
      <KvRow
        label="Chapter"
        :text="`${String(world.chapter)}${world.chapter_title ? ` · ${world.chapter_title}` : ''}`"
      />
      <KvRow label="Arc state">
        <StatusChip :status="world.arc_state" />{{ world.finale_ending ? ` → ${world.finale_ending}` : "" }}
      </KvRow>
      <KvRow label="Premise" :text="world.arc.premise" />
      <KvRow label="Central question" :text="world.arc.central_question" />
      <KvRow label="Pacing" :text="pacing" />
      <KvRow label="Recent beats">
        <ChipList :items="recentBeats(world.beat_history, world.pressure_history)" />
      </KvRow>
    </dl>
  </div>
  <h3>Milestones</h3>
  <div v-for="m in world.arc.milestones" :key="m.id" class="milestone box">
    <StatusChip :status="world.milestone_status[m.id] ?? 'pending'" />{{ " " }}
    <b>{{ m.id }} · {{ m.title }}</b>
    <div class="muted nl">{{ m.completion_condition }}</div>
  </div>
  <h3>Possible endings</h3>
  <PlainList :items="world.arc.possible_endings.map((e) => `${e.title}: ${e.conditions}`)" />
  <h3>Threads</h3>
  <div v-for="t in world.threads" :key="t.id" class="box">
    <StatusChip :status="world.thread_status[t.id] ?? 'open'" />{{ " " }}
    <b>{{ t.id }} · {{ t.title }}</b>
    <div class="muted nl">{{ t.stakes }}</div>
  </div>
  <h3>Revisions</h3>
  <PlainList
    :items="
      world.arc_revisions.map(
        (r) => `turn ${String(r.turn)}: ${r.reason} (replaced ${r.replaced_milestones.join(', ') || '—'})`,
      )
    "
  />
  <template v-if="world.chapters.length">
    <h3>Earlier chapters</h3>
    <div v-for="c in world.chapters" :key="c.number" class="box">
      <b>Chapter {{ c.number }}{{ c.title ? ` · ${c.title}` : "" }}</b>
      <div v-if="c.ending">Ending: {{ c.ending }}</div>
      <div class="muted nl">{{ c.summary }}</div>
    </div>
  </template>
</template>
