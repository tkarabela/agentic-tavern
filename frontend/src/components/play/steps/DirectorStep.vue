<script setup lang="ts">
import { computed } from "vue";

import type { StepOf } from "@/api/types";
import KvRow from "@/components/common/KvRow.vue";
import PlainList from "@/components/common/PlainList.vue";
import { sum } from "@/lib/game";
import { useGameStore } from "@/stores/game";

import NameChips from "../NameChips.vue";

const props = defineProps<{ data: StepOf<"director"> }>();
const game = useGameStore();

const candidates = computed(() =>
  props.data.candidates.map((c, i) => ({
    ...c,
    chosen: i === props.data.chosen_index,
    scoreLines: Object.entries(c.scores).map(([k, v]) => `${k.replace("_", " ")} ${String(v)}`),
    total: sum(c.scores),
  })),
);
</script>

<template>
  <!-- skipped: only the pacing report it would have been given -->
  <template v-if="!data.candidates.length">
    <pre v-if="data.pacing">{{ data.pacing }}</pre>
  </template>
  <template v-else>
    <dl class="kv">
      <KvRow label="Called because" :text="data.reason" />
      <KvRow label="Scene goal" :text="data.scene_goal" />
      <KvRow v-if="data.finale_climax" label="Climax restaged" :text="data.finale_climax" />
      <KvRow v-if="data.finale_ending" label="Finale ending" :text="data.finale_ending" />
      <KvRow v-if="data.pacing" label="Pacing">
        <pre>{{ data.pacing }}</pre>
      </KvRow>
    </dl>
    <h4>Candidate beats</h4>
    <table>
      <tr>
        <th>Beat</th>
        <th>Thread</th>
        <th>Scores</th>
        <th>Σ</th>
      </tr>
      <tr v-for="(c, i) in candidates" :key="i" :class="{ chosen: c.chosen }">
        <td>
          <template v-if="c.chosen">▶ </template>
          <span class="chip">{{ c.kind }}</span
          >{{ " " }}
          <template v-if="c.pressure">
            <span class="chip" :class="`pressure-${c.pressure}`">{{ c.pressure }}</span
            >{{ " " }}
          </template>
          <span class="nl">{{ c.description }}</span>
          <br />
          <span class="muted nl">{{ c.rationale }}</span>
        </td>
        <td>
          {{ c.thread_id }}{{ c.surprise_id ? ` / ${c.surprise_id}` : ""
          }}{{ c.skips_time ? " / skips time" : ""
          }}{{ c.finale_move && c.finale_move !== "none" ? ` / finale: ${c.finale_move}` : "" }}
        </td>
        <td>
          <template v-for="line in c.scoreLines" :key="line">{{ line }}<br /></template>
        </td>
        <td>
          <b>{{ c.total }}</b>
        </td>
      </tr>
    </table>
    <h4>Private directions</h4>
    <PlainList :items="data.actor_directions.map((a) => `${game.nameOf(a.character_id)}: ${a.note}`)" />
    <dl class="kv">
      <KvRow label="Enter"><NameChips :ids="data.enter_character_ids" /></KvRow>
      <KvRow v-if="data.on_line.length" label="On the line">
        <PlainList :items="data.on_line.map((o) => `${game.nameOf(o.character_id)}: ${o.how}`)" />
      </KvRow>
      <KvRow label="Exit"><NameChips :ids="data.exit_character_ids" /></KvRow>
      <KvRow label="Urgent"><NameChips :ids="data.urgent_character_ids" /></KvRow>
      <KvRow label="Milestones">
        <PlainList :items="data.milestone_updates.map((m) => `${m.milestone_id} → ${m.status} ${m.note}`)" />
      </KvRow>
      <KvRow v-if="data.new_threads.length" label="New threads">
        <PlainList :items="data.new_threads.map((t) => `${t.title} — ${t.stakes}`)" />
      </KvRow>
      <KvRow label="Arc revision">
        <template v-if="data.arc_revision_reason">
          <span class="nl">{{ data.arc_revision_reason }}</span>
          <PlainList :items="data.new_milestones.map((m) => `${m.id}: ${m.title}`)" />
        </template>
        <span v-else class="muted">—</span>
      </KvRow>
    </dl>
  </template>
</template>
