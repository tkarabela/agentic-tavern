<script setup lang="ts">
import type { StepOf } from "@/api/types";

defineProps<{ data: StepOf<"scheduler"> }>();

const breakdown = (parts: Record<string, number>) =>
  Object.entries(parts)
    .map(([k, v]) => `${k} +${String(v)}`)
    .join(", ");
</script>

<template>
  <table>
    <tr>
      <th>Character</th>
      <th>Score</th>
      <th>Breakdown</th>
    </tr>
    <tr v-for="s in data.scores" :key="s.id" :class="{ chosen: data.picked.includes(s.id) }">
      <td>{{ data.picked.includes(s.id) ? "▶ " : "" }}{{ s.name }}</td>
      <td>
        <b>{{ s.score }}</b>
      </td>
      <td>{{ breakdown(s.parts) }}</td>
    </tr>
  </table>
  <p class="muted">Threshold {{ data.threshold }}, at most {{ data.max_actors }} actors.</p>
</template>
