<script setup lang="ts">
import { computed } from "vue";

import type { CardDetail } from "@/api/types";
import ChipList from "@/components/common/ChipList.vue";
import KvRow from "@/components/common/KvRow.vue";
import { useInspectorStore } from "@/stores/inspector";

const props = defineProps<{ cardId: string }>();
const store = useInspectorStore();

store.loadRawCard(props.cardId);
const card = computed(() => store.rawCards[props.cardId]);

const FIELDS = [
  "description",
  "personality",
  "scenario",
  "first_mes",
  "mes_example",
  "system_prompt",
  "post_history_instructions",
  "creator_notes",
  "depth_prompt",
] as const satisfies readonly (keyof CardDetail)[];

// card files often use CRLF; show plain line breaks (the length in each summary is the raw field's)
const lf = (text: string) => text.replace(/\r\n?/g, "\n");

const fields = computed(() => {
  const c = card.value;
  return c ? FIELDS.filter((f) => c[f]).map((f) => ({ name: f, length: c[f].length, text: lf(c[f]) })) : [];
});
</script>

<template>
  <div v-if="!card" class="empty">Loading…</div>
  <template v-else>
    <div class="box">
      <dl class="kv">
        <KvRow label="Card ID" :text="card.card_id" />
        <KvRow label="File" :text="card.source_file" />
        <KvRow label="Spec" :text="card.spec" />
        <KvRow label="Creator" :text="card.creator" />
        <KvRow label="Tags"><ChipList :items="card.tags" /></KvRow>
      </dl>
    </div>
    <details v-for="f in fields" :key="f.name" class="box" :open="f.name === 'description' || undefined">
      <summary>
        <b>{{ f.name }}</b> ({{ f.length.toLocaleString() }} chars)
      </summary>
      <pre>{{ f.text }}</pre>
    </details>
    <details v-for="(g, i) in card.alternate_greetings" :key="`alt${i}`" class="box">
      <summary>
        <b>alternate greeting {{ i + 1 }}</b>
      </summary>
      <pre>{{ lf(g) }}</pre>
    </details>
    <details v-for="(e, i) in card.character_book" :key="`lore${i}`" class="box">
      <summary><b>lore:</b> {{ e.name || e.keys.join(", ") }}</summary>
      <pre>{{ lf(e.content) }}</pre>
    </details>
  </template>
</template>
