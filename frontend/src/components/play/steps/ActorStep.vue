<script setup lang="ts">
import type { StepOf } from "@/api/types";
import KvRow from "@/components/common/KvRow.vue";
import PlainList from "@/components/common/PlainList.vue";
import { useGameStore } from "@/stores/game";

defineProps<{ data: StepOf<"actor"> }>();
const game = useGameStore();
</script>

<template>
  <dl class="kv">
    <KvRow label="Perceived" :text="data.perception" />
    <KvRow label="Inner thought">
      <span class="secret nl">{{ data.inner_thought }}</span>
    </KvRow>
    <KvRow label="Intent" :text="data.intent" />
    <KvRow label="Wants to say" :text="data.speech_intent" />
    <KvRow label="Key phrase">
      <div v-if="data.key_phrase" class="quote">“{{ data.key_phrase }}”</div>
      <span v-else class="muted">—</span>
    </KvRow>
    <KvRow label="Action" :text="data.action" />
    <KvRow label="Attempts"><PlainList :items="data.proposed_events" /></KvRow>
    <KvRow label="Reveals">
      <PlainList
        :items="data.reveals.map((r) => `${r.fact} → ${r.recipient_ids.map(game.nameOf).join(', ')}`)"
      />
    </KvRow>
    <KvRow label="Mood" :text="data.mood" />
  </dl>
</template>
