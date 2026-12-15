<script setup lang="ts">
// TASK-117.3: a list of lines edited as a text box, one per line (empty lines are left out).
import { computed, ref, watch } from "vue";

import { fromLines, toLines } from "@/lib/analysisEdit";

const model = defineModel<string[]>({ required: true });
defineProps<{ label: string; hint?: string }>();

const text = ref(toLines(model.value));
const same = (a: readonly string[], b: readonly string[]) => JSON.stringify(a) === JSON.stringify(b);
watch(text, (t) => {
  const lines = fromLines(t);
  if (!same(lines, model.value)) model.value = lines;
});
watch(model, (m) => {
  if (!same(fromLines(text.value), m)) text.value = toLines(m);
});
const rows = computed(() => Math.min(10, Math.max(2, text.value.split("\n").length + 1)));
</script>

<template>
  <label class="field"
    >{{ label }} <span class="hint">· {{ hint ?? "one per line" }}</span>
    <textarea v-model="text" :rows="rows"></textarea>
  </label>
</template>
