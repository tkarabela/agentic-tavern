<script setup lang="ts">
// TASK-056: the fact store per viewer: what holds now (everyone, with who holds each), what one character holds
// (stale versions marked, with how it came to know), who holds an old version, and what the checks refused.
import { computed, ref } from "vue";

import type { FactRecord, GameFacts } from "@/api/types";
import { useGameStore } from "@/stores/game";

const props = defineProps<{ facts: GameFacts }>();
const game = useGameStore();

const ALL = "";
const viewers = computed(() => Object.keys(props.facts.held));
const picked = ref(ALL);
const viewer = computed(() => (viewers.value.includes(picked.value) ? picked.value : ALL));
const held = computed(() => [...(props.facts.held[viewer.value] ?? [])].reverse());
const now = computed(() => [...props.facts.now].reverse());

const STATUS = { current: "", outdated: "outdated: it missed the change", past: "no longer holds" } as const;
const how = (f: FactRecord): string =>
  f.kind === "claim" ? `as ${game.nameOf(f.speaker)} claims` : f.provenance === "told_by" ? "told" : "saw it";
const names = (ids: string[]): string => ids.map(game.nameOf).join(", ");
const closed = (f: FactRecord | null | undefined): string =>
  f ? ` (T${String(f.valid_from)}: ${f.text})` : "";
</script>

<template>
  <p v-if="!facts.now.length && !viewers.length && !facts.refused.length" class="muted">
    No facts yet. With <code>[facts] enabled</code> on, the chronicler records the lasting facts of each turn
    (or of each closed scene) after its prose.
  </p>
  <template v-else>
    <nav class="tabs small">
      <button :class="{ active: viewer === ALL }" @click="picked = ALL">Now</button>
      <button v-for="id in viewers" :key="id" :class="{ active: viewer === id }" @click="picked = id">
        {{ game.nameOf(id) }}
      </button>
    </nav>
    <table v-if="viewer === ALL">
      <tr>
        <th>Since</th>
        <th>Fact</th>
        <th>Held by</th>
      </tr>
      <tr v-for="v in now" :key="v.fact.id">
        <td>
          T{{ v.fact.valid_from }}
          <div class="muted">{{ v.fact.event_id }}</div>
        </td>
        <td>
          <span class="nl">{{ v.fact.text }}</span>
          <div v-if="v.fact.kind === 'claim'" class="muted">a claim by {{ game.nameOf(v.fact.speaker) }}</div>
        </td>
        <td class="muted">{{ names(v.holders) }}</td>
      </tr>
    </table>
    <table v-else>
      <tr>
        <th>Since</th>
        <th>Fact</th>
        <th>How</th>
      </tr>
      <tr v-for="h in held" :key="h.fact.id" :class="{ muted: h.status === 'past' }">
        <td>
          T{{ h.fact.valid_from }}
          <div class="muted">{{ h.fact.event_id }}</div>
        </td>
        <td>
          <span class="nl">{{ h.fact.text }}</span>
          <div v-if="h.status !== 'current'" :class="h.status === 'outdated' ? 'warn' : 'muted'">
            {{ STATUS[h.status] }}{{ closed(h.closed_by) }}
          </div>
        </td>
        <td class="muted">{{ how(h.fact) }}</td>
      </tr>
    </table>
    <template v-if="viewer === ALL && facts.outdated.length">
      <h4>Held in an old version</h4>
      <table>
        <tr v-for="o in facts.outdated" :key="o.fact.id">
          <td>{{ names(o.holders) }}</td>
          <td>
            <span class="nl">{{ o.fact.text }}</span>
            <div class="muted">since T{{ o.closed_by.valid_from }}: {{ o.closed_by.text }}</div>
          </td>
        </tr>
      </table>
    </template>
    <template v-if="viewer === ALL && facts.refused.length">
      <h4>Refused by the checks</h4>
      <table>
        <tr v-for="(r, i) in facts.refused" :key="i">
          <td>{{ r.unit }}</td>
          <td>
            <code>{{ JSON.stringify(r.raw) }}</code>
            <div class="warn">{{ r.reason }}</div>
          </td>
        </tr>
      </table>
    </template>
  </template>
</template>
