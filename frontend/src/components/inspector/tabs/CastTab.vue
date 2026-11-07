<script setup lang="ts">
import type { SessionState } from "@/api/types";
import ChipList from "@/components/common/ChipList.vue";
import KnowledgeList from "@/components/common/KnowledgeList.vue";
import KvRow from "@/components/common/KvRow.vue";
import PlainList from "@/components/common/PlainList.vue";

import PendingStage from "../PendingStage.vue";

defineProps<{ state: SessionState }>();
</script>

<template>
  <PendingStage v-if="!state.characters.length" :state="state" stage="characters" />
  <div v-else class="grid">
    <div v-for="c in state.characters" :key="c.id" class="box">
      <h3>
        {{ c.name }} <span class="chip">{{ c.role }}</span> {{ " "
        }}<span class="muted" style="font-size: 12px">id: {{ c.id }}</span>
      </h3>
      <p class="nl">{{ c.summary }}</p>
      <dl class="kv">
        <KvRow label="Appearance" :text="c.appearance" />
        <KvRow label="Traits"><ChipList :items="c.traits" /></KvRow>
        <KvRow label="Backstory" :text="c.backstory" />
      </dl>
      <h4>Goals</h4>
      <dl class="kv">
        <KvRow label="Immediate"><PlainList :items="c.goals.immediate" /></KvRow>
        <KvRow label="Long-term"><PlainList :items="c.goals.long_term" /></KvRow>
      </dl>
      <h4>Fears / wounds</h4>
      <PlainList :items="c.fears" />
      <h4 class="secret">Secrets</h4>
      <PlainList :items="c.secrets" />
      <h4>Knows</h4>
      <KnowledgeList :items="c.knowledge" />
      <h4>Does not know</h4>
      <PlainList :items="c.knowledge_limits" />
      <h4>Voice</h4>
      <dl class="kv">
        <KvRow label="Patterns"><PlainList :items="c.voice.speech_patterns" /></KvRow>
        <KvRow label="Vocabulary" :text="c.voice.vocabulary" />
      </dl>
      <div v-for="(line, i) in c.voice.sample_lines" :key="i" class="quote nl">{{ line }}</div>
      <h4>Relationships</h4>
      <table v-if="c.relationships.length">
        <tbody>
          <tr v-for="(r, i) in c.relationships" :key="i">
            <td>
              <b>{{ r.target }}</b>
            </td>
            <td>
              <span class="nl">{{ r.stance }}</span>
              <template v-if="r.notes"
                ><br /><span class="muted nl">{{ r.notes }}</span></template
              >
            </td>
          </tr>
        </tbody>
      </table>
      <span v-else class="muted">—</span>
      <h4>Toward the player</h4>
      <dl class="kv">
        <KvRow label="History" :text="c.history_with_player" />
        <KvRow label="Stance" :text="c.stance_toward_player" />
      </dl>
      <h4>Beliefs about the player</h4>
      <KnowledgeList :items="c.beliefs_about_player" />
      <h4>Portrayal boundaries</h4>
      <PlainList :items="c.boundaries" />
    </div>
  </div>
</template>
