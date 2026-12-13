<script setup lang="ts">
// TASK-117.3: what someone knows, one row per fact, each stated by the card or inferred.
import type { Knowledge } from "@/api/types";

const model = defineModel<Knowledge[]>({ required: true });
defineProps<{ label: string }>();
</script>

<template>
  <div class="field">
    <label>{{ label }}</label>
    <div v-for="(k, i) in model" :key="i" class="edit-row">
      <input v-model="k.fact" :aria-label="`${label} ${String(i + 1)}`" />
      <select v-model="k.provenance" aria-label="Source">
        <option value="card">card</option>
        <option value="inferred">inferred</option>
      </select>
      <button type="button" class="secondary" title="Remove" @click="model.splice(i, 1)">✕</button>
    </div>
    <button type="button" class="secondary small-btn" @click="model.push({ fact: '', provenance: 'card' })">
      + Fact
    </button>
  </div>
</template>
