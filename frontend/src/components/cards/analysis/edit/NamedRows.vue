<script setup lang="ts">
// TASK-117.3: named places, things or factions of the card, one row each: the name as the card writes it, and what
// it is.
import type { NamedEntity } from "@/api/types";

const model = defineModel<NamedEntity[]>({ required: true });
defineProps<{ label: string }>();
</script>

<template>
  <div class="field">
    <label>{{ label }}</label>
    <div v-for="(e, i) in model" :key="i" class="edit-row">
      <input
        v-model="e.name"
        placeholder="name, as the card writes it"
        :aria-label="`${label} ${String(i + 1)}`"
      />
      <input v-model="e.description" placeholder="what it is" aria-label="Description" />
      <button type="button" class="secondary" title="Remove" @click="model.splice(i, 1)">✕</button>
    </div>
    <button type="button" class="secondary small-btn" @click="model.push({ name: '', description: '' })">
      + Add
    </button>
  </div>
</template>
