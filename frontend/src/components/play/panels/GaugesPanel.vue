<script setup lang="ts">
// TASK-051: the card's gauges (TASK-036, TASK-045): each value with its range, rule, thresholds and floor, the
// alerts the director has not had yet, and the log every value is folded from.
import { computed } from "vue";

import type { GameWorld, GaugeDef } from "@/api/types";
import KvRow from "@/components/common/KvRow.vue";
import PlainList from "@/components/common/PlainList.vue";
import { entityName } from "@/lib/game";
import { useGameStore } from "@/stores/game";

import NameChips from "../NameChips.vue";
import BriefingBox from "./BriefingBox.vue";

const props = defineProps<{ world: GameWorld }>();
const game = useGameStore();
const defs = computed(() => props.world.gauges?.defs ?? []);
const read = (id: string) => game.readout?.gauges.find((g) => g.id === id);
const log = computed(() => [...props.world.gauge_log].reverse());
const labelOf = (id: string): string => defs.value.find((d) => d.id === id)?.label ?? id;
const unitOf = (id: string): string => defs.value.find((d) => d.id === id)?.unit ?? "";

const inForce = (d: GaugeDef, at: number): boolean => read(d.id)?.in_force?.at === at;
</script>

<template>
  <p v-if="world.gauges?.format" class="muted">
    Status line: <code>{{ world.gauges.format }}</code>
  </p>
  <details v-for="d in defs" :key="d.id" class="box gauge" open>
    <summary>
      <b>{{ `${d.label} ` }}</b>
      <span class="chip">{{ read(d.id)?.shown ?? "?" }}</span>
      <span class="muted">{{ d.minimum }}–{{ d.maximum }}{{ d.unit }}</span>
      {{ " " }}
      <span v-if="d.removed" class="chip st-ended">removed</span>
      <span
        v-else-if="read(d.id)?.floor_open"
        class="chip st-blocked"
        title="what the floor means is not played yet"
        >at its floor · to be played</span
      >
      <span v-else-if="read(d.id)?.at_floor" class="chip st-landed">at its floor · played</span>
      <span class="chip inferred">{{ d.id }}</span>
    </summary>
    <dl class="kv">
      <KvRow label="Measures" :text="d.measures" />
      <KvRow
        label="Rule"
        :text="d.driver ? `“${d.driver}” (${d.direction ?? '?'})` : 'none: moved only by events'"
      />
      <KvRow label="Thresholds">
        <template v-if="d.thresholds.length">
          <div v-for="t in d.thresholds" :key="t.at" :class="{ held: inForce(d, t.at) }">
            {{ inForce(d, t.at) ? "● " : "" }}at {{ t.at }}{{ d.unit }}: {{ t.direction }}
          </div>
        </template>
        <span v-else class="muted">—</span>
      </KvRow>
      <KvRow label="Read by">
        <NameChips v-if="d.perceived_by.length" :ids="d.perceived_by" />
        <span v-else class="muted">everyone present</span>
      </KvRow>
      <KvRow
        v-if="read(d.id)?.place_id"
        label="Place"
        :text="`${entityName(world, read(d.id)?.place_id ?? '')}${read(d.id)?.away ? ` — the people are away, in ${read(d.id)?.away}` : ''}`"
      />
    </dl>
  </details>
  <div v-if="world.gauge_alerts.length" class="box warn">
    <h3>Crossed since the director last ran</h3>
    <PlainList :items="world.gauge_alerts" />
  </div>
  <h3>Log</h3>
  <table>
    <tr>
      <th>Turn</th>
      <th>Gauge</th>
      <th>Change</th>
      <th>Cause</th>
    </tr>
    <tr v-for="(c, i) in log" :key="i">
      <td>T{{ c.turn }}</td>
      <td>{{ labelOf(c.gauge_id) }}</td>
      <td>
        <template v-if="c.source === 'played'">floor played</template>
        <template v-else-if="c.set_to != null">set {{ c.set_to }}{{ unitOf(c.gauge_id) }}</template>
        <template v-else>{{ c.delta >= 0 ? "+" : "" }}{{ c.delta }}</template>
        <span class="chip inferred">{{ c.source }}{{ c.step ? ` · ${c.step}` : "" }}</span>
        <span v-if="c.clamped" class="chip">clamped</span>
      </td>
      <td class="nl">{{ c.event_id ? `${c.event_id}: ` : "" }}{{ c.cause }}</td>
    </tr>
  </table>
  <details v-if="world.gauges?.card_sentences.length" class="box">
    <summary class="muted">The card's sentences about the line (left out of the style directives)</summary>
    <PlainList :items="world.gauges.card_sentences" />
  </details>
  <BriefingBox :keys="['gauges']" />
</template>

<style scoped>
.gauge {
  margin-bottom: 6px;
}
.held {
  font-weight: 600;
}
</style>
