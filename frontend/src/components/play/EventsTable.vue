<script setup lang="ts">
import type { AcceptedEvent } from "@/api/types";

import NameChips from "./NameChips.vue";

defineProps<{ events: readonly AcceptedEvent[] }>();
</script>

<template>
  <table v-if="events.length">
    <tr>
      <th>Event</th>
      <th>Actors</th>
      <th>Witnesses</th>
      <th></th>
    </tr>
    <tr v-for="(ev, i) in events" :key="i">
      <td class="nl">{{ ev.description }}</td>
      <td><NameChips :ids="ev.actor_ids" /></td>
      <td><NameChips :ids="ev.witness_ids" /></td>
      <td>
        <span v-if="ev.public" class="chip">public</span>
        <span v-else class="chip inferred">private</span>
      </td>
    </tr>
  </table>
  <span v-else class="muted">—</span>
</template>
