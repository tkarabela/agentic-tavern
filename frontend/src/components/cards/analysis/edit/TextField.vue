<script setup lang="ts">
// TASK-117.3: a text field of what ingestion made of a card: a line (rows 0) or a text box.
const model = defineModel<string>({ required: true });
withDefaults(defineProps<{ label: string; rows?: number; hint?: string }>(), { rows: 0, hint: "" });
</script>

<template>
  <label class="field"
    >{{ label }} <span v-if="hint" class="hint">· {{ hint }}</span>
    <input v-if="!rows" v-model="model" />
    <textarea v-else v-model="model" :rows="rows"></textarea>
  </label>
</template>
