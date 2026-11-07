<script setup lang="ts">
import type { StepOf } from "@/api/types";
import KvRow from "@/components/common/KvRow.vue";
import PlainList from "@/components/common/PlainList.vue";

defineProps<{ data: StepOf<"continuity"> }>();
</script>

<template>
  <dl class="kv">
    <KvRow label="Verdict">
      <span class="chip" :class="`verdict-${data.verdict}`">{{ data.verdict }}</span>
      {{ data.rewrite ? " → rewrite requested" : "" }}{{ data.final ? " (final check)" : "" }}
    </KvRow>
    <KvRow label="Planner editor">
      <template v-if="data.llm">on</template>
      <span v-else class="muted">off ([game] continuity_check = false)</span>
    </KvRow>
    <KvRow label="Deterministic checks">
      <PlainList v-if="data.checks.length" :items="data.checks" />
      <span v-else class="muted">passed</span>
    </KvRow>
    <KvRow v-if="data.suspects.length" label="Keyword suspects">
      <PlainList :items="data.suspects.map((s) => `…${s}… (judged by the editor)`)" />
    </KvRow>
  </dl>
  <table v-if="data.issues.length">
    <tr>
      <th>Kind</th>
      <th>Where / problem</th>
      <th>Fix for the writer</th>
    </tr>
    <tr v-for="(i, n) in data.issues" :key="n">
      <td>
        <span class="chip">{{ i.kind }}</span>
      </td>
      <td>
        <div class="quote">{{ i.quote }}</div>
        <span class="nl">{{ i.problem }}</span>
      </td>
      <td class="nl">{{ i.fix }}</td>
    </tr>
  </table>
  <p v-else class="muted">No continuity issues.</p>
  <template v-if="data.notes">
    <h4>Notes sent to the writer</h4>
    <div class="warn">{{ data.notes }}</div>
  </template>
</template>
