<script setup lang="ts">
import type { BeatSheet } from "@/api/types";
import KvRow from "@/components/common/KvRow.vue";
import PlainList from "@/components/common/PlainList.vue";
import { useGameStore } from "@/stores/game";

defineProps<{ sheet: BeatSheet }>();
const game = useGameStore();
</script>

<template>
  <dl class="kv"><KvRow label="Outcome" :text="sheet.outcome" /></dl>
  <table v-if="sheet.moments.length">
    <tr>
      <th>Who</th>
      <th>Does</th>
      <th>Says (gist)</th>
    </tr>
    <tr v-for="(m, i) in sheet.moments" :key="i">
      <td>
        <template v-if="m.who">{{ game.nameOf(m.who) }}</template>
        <span v-else class="muted">world</span>
        <template v-if="m.tone"
          ><br /><span class="chip">{{ m.tone }}</span></template
        >
      </td>
      <td class="nl">{{ m.does }}</td>
      <td>
        <span class="nl">{{ m.says }}</span>
        <div v-if="m.key_phrase" class="quote">“{{ m.key_phrase }}”</div>
      </td>
    </tr>
  </table>
  <dl class="kv">
    <KvRow label="May state"><PlainList :items="sheet.may_state" /></KvRow>
    <KvRow label="Ends on" :text="sheet.closing_hook" />
    <KvRow label="Length"
      ><span class="chip">{{ sheet.length }}</span></KvRow
    >
  </dl>
</template>
