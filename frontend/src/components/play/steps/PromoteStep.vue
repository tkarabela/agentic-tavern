<script setup lang="ts">
// 0.4.1: a person introduced in play who kept appearing, made an actor of their own.
import type { StepOf } from "@/api/types";
import KvRow from "@/components/common/KvRow.vue";
import PlainList from "@/components/common/PlainList.vue";

defineProps<{ data: StepOf<"promote"> }>();
</script>

<template>
  <dl class="kv">
    <KvRow v-if="data.manual" label="Asked by" text="the player (Make actor)" />
    <KvRow v-else label="Seen in turns" :text="data.seen_turns.join(', ')" />
    <KvRow v-if="data.brief" label="Brief (canon)"
      ><span class="nl">{{ data.brief }}</span></KvRow
    >
    <KvRow
      label="Built from"
      :text="`${String(data.events.length)} events they know, ${String(data.mentions.length)} that name them`"
    />
    <KvRow v-if="data.backstory.length" label="Backstory"><PlainList :items="data.backstory" /></KvRow>
    <KvRow v-if="data.error" label="Error"
      ><span class="warn">{{ data.error }}</span></KvRow
    >
    <template v-if="data.character">
      <KvRow label="Summary" :text="data.character.summary" />
      <KvRow label="Manner" :text="data.character.traits.join(', ')" />
      <KvRow label="Toward player" :text="data.character.stance_toward_player" />
      <KvRow label="Immediate goals"><PlainList :items="data.character.goals.immediate" /></KvRow>
      <KvRow label="Long-term goals"><PlainList :items="data.character.goals.long_term" /></KvRow>
      <KvRow label="Sounds like"><PlainList :items="data.character.voice.sample_lines" /></KvRow>
    </template>
  </dl>
</template>
