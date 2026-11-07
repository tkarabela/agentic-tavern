<script setup lang="ts">
import { computed } from "vue";
import { useRouter } from "vue-router";

import type { SessionState } from "@/api/types";
import ChipList from "@/components/common/ChipList.vue";
import KvRow from "@/components/common/KvRow.vue";
import MarkdownText from "@/components/common/MarkdownText.vue";
import PlainList from "@/components/common/PlainList.vue";
import { snippet, useOpenings } from "@/composables/useOpenings";
import { charName, playable, stage, threadTitle } from "@/lib/session";
import { playRoute } from "@/router";
import { useInspectorStore } from "@/stores/inspector";

import IngestOneButton from "../IngestOneButton.vue";
import PendingStage from "../PendingStage.vue";

const props = defineProps<{ state: SessionState }>();
const store = useInspectorStore();
const router = useRouter();

async function play(cardId: string): Promise<void> {
  const gameId = await store.startGame(cardId);
  if (gameId) await router.push(playRoute(gameId));
}

const s = computed(() => props.state);
const canPlay = computed(() => playable(s.value));
const validated = computed(() => stage(s.value, "validate")?.status === "done");
const names = (ids: readonly string[]) => ids.map((id) => charName(s.value, id));

// cards with several openings (alternate greetings): pick which one the game starts from
const { count: openingCount, texts: openingTexts, pick: opening } = useOpenings(s, canPlay);
const preview = computed(() => (openingCount.value > 1 ? openingTexts.value[opening.value] : undefined));
</script>

<template>
  <PendingStage v-if="!s.analysis" :state="s" stage="analyze" />
  <template v-else>
    <div class="play-bar">
      <button type="button" class="play-btn" :disabled="!canPlay" @click="play(s.card_id)">
        ▶ Play this story
      </button>
      <label
        v-if="openingCount > 1"
        class="opening-pick"
        :title="`This card has ${openingCount} openings. Any but the first costs two extra LLM calls the first time it is played in this run.`"
      >
        Opening
        <select v-model.number="opening">
          <option v-for="i in openingCount" :key="i" :value="i - 1">
            {{ i }}{{ i === 1 ? " (first message)" : ""
            }}{{ openingTexts[i - 1] ? ` — ${snippet(openingTexts[i - 1] ?? "")}` : "" }}
          </option>
        </select>
      </label>
      <span class="muted">{{
        canPlay
          ? `Starts a new game from run ${s.run_id}.`
          : "Available once ingestion of this card has finished."
      }}</span>
      <IngestOneButton :card-id="s.card_id" />
    </div>
    <details v-if="preview" class="box opening-preview">
      <summary>Opening {{ opening + 1 }} of {{ openingCount }}</summary>
      <MarkdownText :text="preview" />
    </details>

    <div class="grid">
      <div class="box">
        <h3>Card</h3>
        <dl class="kv">
          <KvRow label="Kind"
            ><span class="chip">{{ s.analysis.card_kind }}</span></KvRow
          >
          <KvRow label="Implied player role" :text="s.analysis.implied_player_role" />
          <KvRow label="Opening situation" :text="s.analysis.opening_situation" />
        </dl>
        <h4>Cast found in card</h4>
        <table>
          <tbody>
            <tr>
              <th>Name</th>
              <th>Role</th>
              <th>Summary</th>
            </tr>
            <tr v-for="(c, i) in s.analysis.cast" :key="i">
              <td>{{ c.name }}</td>
              <td>
                <span class="chip">{{ c.role }}</span>
              </td>
              <td class="nl">{{ c.summary }}</td>
            </tr>
          </tbody>
        </table>
      </div>

      <div class="box">
        <h3>Setting: {{ s.analysis.setting.name }}</h3>
        <dl class="kv">
          <KvRow label="Genre" :text="s.analysis.setting.genre" />
          <KvRow label="Era" :text="s.analysis.setting.era" />
          <KvRow label="Tone" :text="s.analysis.setting.tone" />
          <KvRow label="Summary" :text="s.analysis.setting.summary" />
        </dl>
        <h4>World rules</h4>
        <PlainList :items="s.analysis.setting.world_rules" />
      </div>

      <div class="box">
        <h3>Opening scene snapshot</h3>
        <dl v-if="s.scene" class="kv">
          <KvRow label="Location" :text="s.scene.location" />
          <KvRow label="Time" :text="s.scene.time" />
          <KvRow label="Atmosphere" :text="s.scene.atmosphere" />
          <KvRow label="Present"><ChipList :items="names(s.scene.present_character_ids)" /></KvRow>
          <KvRow label="Objects"><ChipList :items="s.scene.notable_objects" /></KvRow>
          <KvRow label="Active threads">
            <ChipList :items="s.scene.active_thread_ids.map((t) => threadTitle(s, t))" />
          </KvRow>
          <KvRow label="Scene goal" :text="s.scene.scene_goal" />
        </dl>
        <PendingStage v-else :state="s" stage="director" />
      </div>

      <div class="box">
        <h3>Threads</h3>
        <template v-if="s.threads.length">
          <p v-for="t in s.threads" :key="t.id">
            <b>{{ t.id }} · {{ t.title }}</b
            ><br /><span class="nl">{{ t.description }}</span
            ><br />
            <span class="muted">Stakes:</span> <span class="nl">{{ t.stakes }}</span
            ><br />
            <ChipList :items="names(t.involved_character_ids)" />
          </p>
        </template>
        <PendingStage v-else :state="s" stage="director" />
      </div>

      <div class="box">
        <h3>Canon facts</h3>
        <PlainList :items="s.analysis.canon_facts" />
      </div>

      <div class="box">
        <h3>Style directives (OOC, kept out of fiction)</h3>
        <PlainList :items="s.analysis.style_directives" />
        <h4>Content notes</h4>
        <PlainList :items="s.analysis.content_notes" />
      </div>

      <div class="box">
        <h3>Validation warnings</h3>
        <template v-if="validated">
          <template v-if="s.validation_warnings.length">
            <div v-for="(w, i) in s.validation_warnings" :key="i" class="warn">{{ w }}</div>
          </template>
          <span v-else class="muted">None.</span>
        </template>
        <PendingStage v-else :state="s" stage="validate" />
      </div>
    </div>
  </template>
</template>
