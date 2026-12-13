<script setup lang="ts">
// 0.4.1: a person introduced in play who kept appearing, made an actor of their own. TASK-116.3: or a person the
// player added (/add-character), whose goals, secrets and past are folded away, so a villain added is not spoiled.
import type { StepOf } from "@/api/types";
import KvRow from "@/components/common/KvRow.vue";
import PlainList from "@/components/common/PlainList.vue";

defineProps<{ data: StepOf<"promote"> }>();
</script>

<template>
  <dl class="kv">
    <KvRow v-if="data.added" label="Asked by" text="the player (/add-character): not in the story yet" />
    <KvRow v-else-if="data.manual" label="Asked by" text="the player (Make actor)" />
    <KvRow v-else label="Seen in turns" :text="data.seen_turns.join(', ')" />
    <KvRow v-if="data.brief" :label="data.added ? 'Description (canon)' : 'Brief (canon)'"
      ><span class="nl">{{ data.brief }}</span></KvRow
    >
    <KvRow
      v-if="!data.added"
      label="Built from"
      :text="`${String(data.events.length)} events they know, ${String(data.mentions.length)} that name them`"
    />
    <KvRow v-if="data.backstory.length && !data.added" label="Backstory"
      ><PlainList :items="data.backstory"
    /></KvRow>
    <KvRow v-if="data.error" label="Error"
      ><span class="warn">{{ data.error }}</span></KvRow
    >
    <template v-if="data.character">
      <KvRow label="Summary" :text="data.character.summary" />
      <KvRow label="Manner" :text="data.character.traits.join(', ')" />
      <KvRow label="Toward player" :text="data.character.stance_toward_player" />
      <template v-if="!data.added">
        <KvRow label="Immediate goals"><PlainList :items="data.character.goals.immediate" /></KvRow>
        <KvRow label="Long-term goals"><PlainList :items="data.character.goals.long_term" /></KvRow>
      </template>
      <KvRow label="Sounds like"><PlainList :items="data.character.voice.sample_lines" /></KvRow>
    </template>
  </dl>
  <details v-if="data.added && data.character" class="spoilers">
    <summary class="muted">goals, secrets &amp; past (spoilers)</summary>
    <dl class="kv">
      <KvRow label="Immediate goals"><PlainList :items="data.character.goals.immediate" /></KvRow>
      <KvRow label="Long-term goals"><PlainList :items="data.character.goals.long_term" /></KvRow>
      <KvRow label="Secrets"><PlainList :items="data.character.secrets" /></KvRow>
      <KvRow v-if="data.backstory.length" label="Backstory"><PlainList :items="data.backstory" /></KvRow>
      <KvRow v-if="data.checked.length" label="The check found"><PlainList :items="data.checked" /></KvRow>
    </dl>
  </details>
</template>
