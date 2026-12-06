<script setup lang="ts">
import { computed } from "vue";

import type { GameWorld } from "@/api/types";
import ChipList from "@/components/common/ChipList.vue";
import KvRow from "@/components/common/KvRow.vue";
import PlainList from "@/components/common/PlainList.vue";
import { entityName, recentBeats } from "@/lib/game";

import StatusChip from "../StatusChip.vue";

const props = defineProps<{ world: GameWorld }>();
const pacing = computed(() => {
  const w = props.world;
  return (
    `${String(w.turn - w.scene_start_turn)} turns in scene · ${String(w.turn - w.last_advance_turn)} since anything ` +
    `consequential · ${String(w.turn - w.last_arc_turn)} since the arc moved`
  );
});
// TASK-051: a milestone's calendar day (TASK-034), sent but left out of the schema (0: none)
const dayOf = (m: object): number => ("day" in m && typeof m.day === "number" ? m.day : 0);
// TASK-051: the bookkeeping the director's runs and the finale are decided by
const director = computed(() => {
  const w = props.world;
  const last = w.last_director_turn >= 0 ? `last ran T${String(w.last_director_turn)}` : "not run yet";
  return `${last}${w.force_director ? " · runs next turn" : ""} · last milestone T${String(w.last_milestone_turn)}`;
});
const at = (t: number, what: string): string => (t ? `${what} T${String(t)}` : "");
const climax = computed(() => {
  const w = props.world;
  return [
    at(w.climax_put_turn, "put"),
    at(w.climax_restaged_turn, "restaged"),
    at(w.climax_resolved_turn, "resolved"),
  ]
    .filter(Boolean)
    .join(" · ");
});
const reads = computed(() =>
  Object.entries(props.world.finale_reads).map(
    ([t, r]) => `T${t}: ${r.answer}${r.matches ? ` (${r.matches})` : ""}${r.words ? ` — “${r.words}”` : ""}`,
  ),
);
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
      <KvRow label="Chapter began" :text="`T${String(world.chapter_start_turn)}`" />
      <KvRow label="Director" :text="director" />
      <KvRow v-if="world.used_surprise_ids.length" label="Surprises used"
        ><ChipList :items="world.used_surprise_ids"
      /></KvRow>
    </dl>
  </div>
  <div v-if="world.arc_state !== 'active' || world.finale_turn || world.finale_staged" class="box">
    <h3>Finale</h3>
    <dl class="kv">
      <KvRow label="Began" :text="world.finale_turn ? `T${String(world.finale_turn)}` : ''" />
      <KvRow label="Staged" :text="world.finale_staged ? 'yes' : 'no'" />
      <KvRow label="Climax" :text="climax" />
      <KvRow
        v-if="world.climax_location"
        label="Climax at"
        :text="entityName(world, world.climax_location)"
      />
      <KvRow v-if="world.climax_answers.length" label="Answers put"
        ><PlainList :items="world.climax_answers"
      /></KvRow>
      <KvRow v-if="reads.length" label="Player's answers"><PlainList :items="reads" /></KvRow>
    </dl>
  </div>
  <template v-if="world.direction">
    <!-- TASK-091: the direction above the chapters, planner state (never in the player's view) -->
    <h3>Story direction</h3>
    <div class="box">
      <dl class="kv">
        <KvRow label="Premise" :text="world.direction.premise" />
        <KvRow label="Central question" :text="world.direction.central_question" />
        <KvRow label="Possible endings"><PlainList :items="world.direction.possible_endings" /></KvRow>
        <KvRow label="This chapter's job" :text="world.direction.next_chapter" />
        <!-- TASK-096: the choices made, kept by the engine as each close wrote them -->
        <KvRow v-if="world.kept_choices.length" label="Choices made">
          <PlainList :items="world.kept_choices.map((c) => `${String(c.chapter)}: ${c.choice}`)" />
        </KvRow>
      </dl>
    </div>
  </template>
  <h3>Milestones</h3>
  <div v-for="m in world.arc.milestones" :key="m.id" class="milestone box">
    <StatusChip :status="world.milestone_status[m.id] ?? 'pending'" />{{ " " }}
    <b>{{ m.id }} · {{ m.title }}</b>
    <span v-if="m.weight === 'minor'" class="chip inferred">minor</span>
    <span v-if="dayOf(m)" class="chip" title="its calendar day">day {{ dayOf(m) }}</span>
    <span v-if="world.milestone_active_since[m.id] != null" class="chip inferred"
      >active since T{{ world.milestone_active_since[m.id] }}</span
    >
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
