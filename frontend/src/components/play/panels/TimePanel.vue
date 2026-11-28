<script setup lang="ts">
// TASK-051: the scene's clock (TASK-042, TASK-046): now, the times set, every step it moved by; and the card's
// calendar (TASK-034) day by day, each event played, due or later.
import { computed } from "vue";

import type { GameWorld } from "@/api/types";
import KvRow from "@/components/common/KvRow.vue";
import { clockDigits, span, WEEKDAYS } from "@/lib/game";
import { useGameStore } from "@/stores/game";

import BriefingBox from "./BriefingBox.vue";

const props = defineProps<{ world: GameWorld }>();
const game = useGameStore();
const now = computed(() => game.readout?.clock ?? null);
const clock = computed(() => props.world.clock);
const steps = computed(() => [...(clock.value?.steps ?? [])].reverse());
const times = computed(() => {
  const all = game.readout?.appointments ?? [];
  return [...all.filter((a) => a.done_turn < 0), ...all.filter((a) => a.done_turn >= 0)];
});
const cal = computed(() => game.readout?.calendar ?? null);
const days = computed(() =>
  (props.world.calendar?.days ?? []).map((d, i) => ({
    name: d.name,
    index: i,
    events: (cal.value?.events ?? []).filter((e) => e.day === i),
  })),
);
const opening = computed(() => {
  const c = clock.value;
  if (!c) return "";
  const parts = [
    c.opening && `“${c.opening}”`,
    `at ${clockDigits(c.start)}${c.approximate ? " (approximate)" : ""}`,
    c.weekday >= 0 ? (WEEKDAYS[c.weekday] ?? "") : "",
  ];
  return parts.filter(Boolean).join(", ");
});
</script>

<template>
  <div v-if="!clock" class="muted">This game keeps no clock (a save from before TASK-042).</div>
  <template v-else>
    <div class="box">
      <dl class="kv">
        <KvRow label="Now" :text="world.scene.time" />
        <KvRow v-if="now" label="Clock">
          day {{ now.day + 1 }}{{ now.day_name ? ` (${now.day_name})` : "" }}, {{ now.time }}
          <span class="muted">· minute {{ now.minute }}</span>
          <span v-if="now.night_ending" class="chip st-in_progress" title="only the player turns the day"
            >night ending</span
          >
        </KvRow>
        <KvRow v-if="now" label="This scene" :text="`${span(now.scene_minutes)} since it began`" />
        <KvRow label="Opening" :text="opening" />
        <KvRow
          label="Precision"
          :text="`${clock.precision}${clock.style ? ` · written ${clock.style}` : ''}${clock.era ? ` · ${clock.era}` : ''}`"
        />
      </dl>
    </div>
    <h3>Times set</h3>
    <p v-if="!times.length" class="muted">None.</p>
    <table v-else>
      <tr>
        <th>ID</th>
        <th>What</th>
        <th>When</th>
      </tr>
      <tr v-for="a in times" :key="a.id" :class="{ muted: a.done_turn >= 0 }">
        <td>{{ a.id }}</td>
        <td class="nl">{{ a.what }}</td>
        <td>
          {{ a.when }}
          <span v-if="a.done_turn >= 0" class="chip st-ended">done T{{ a.done_turn }}</span>
        </td>
      </tr>
    </table>
  </template>
  <template v-if="world.calendar?.days.length && cal">
    <h3>Calendar · {{ cal.today_label }}</h3>
    <p v-if="world.calendar.parts.length || world.calendar.rules.length" class="muted">
      {{ world.calendar.parts.length ? `Parts of the day: ${world.calendar.parts.join(", ")}. ` : "" }}
      {{ world.calendar.rules.join(" ") }}
    </p>
    <div v-for="d in days" :key="d.index" class="box day" :class="{ today: d.index === cal.today }">
      <b>{{ d.name }}</b>
      <span v-if="d.index === cal.today" class="chip st-in_progress">today</span>
      <div v-for="e in d.events" :key="e.id" class="event">
        <span
          class="chip"
          :class="e.state === 'played' ? 'st-landed' : e.state === 'due' ? 'st-in_progress' : 'inferred'"
        >
          {{ e.id }} · {{ e.state }}{{ e.played_turn >= 0 ? ` T${String(e.played_turn)}` : "" }}
        </span>
        <span v-if="e.part" class="muted">({{ e.part }})</span> {{ e.text }}
      </div>
    </div>
  </template>
  <template v-if="clock">
    <h3>Clock steps</h3>
    <table>
      <tr>
        <th>Turn</th>
        <th class="n">Moved</th>
        <th>Step</th>
        <th>By</th>
      </tr>
      <tr v-for="(s, i) in steps" :key="i">
        <td>T{{ s.turn }}</td>
        <td class="n">{{ span(s.minutes) }}</td>
        <td>
          {{ s.step }}
          <span v-if="s.held" class="chip" title="the rules held this much back"
            >held {{ span(s.held) }}</span
          >
          <span v-if="s.night" class="chip inferred" title="ran on through the night: the day did not turn"
            >through the night</span
          >
        </td>
        <td>{{ s.by }}</td>
      </tr>
    </table>
  </template>
  <BriefingBox :keys="['clock', 'calendar']" />
</template>

<style scoped>
.day {
  margin-bottom: 6px;
}
.day.today {
  border-color: var(--accent);
}
.event {
  margin-top: 3px;
}
td.n,
th.n {
  text-align: right;
  white-space: nowrap;
}
</style>
