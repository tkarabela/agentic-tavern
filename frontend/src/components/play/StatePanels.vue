<script setup lang="ts">
// The world beside the chat: scene, cast, places, the clock, gauges, who knows what, each character's memories, the
// facts and who holds them, the arc, the ledger, the token usage, the raw JSON.
import { computed, ref, watch } from "vue";

import { storageGet, storageSet } from "@/lib/storage";
import { useGameStore } from "@/stores/game";

import ArcPanel from "./panels/ArcPanel.vue";
import CastPanel from "./panels/CastPanel.vue";
import FactsPanel from "./panels/FactsPanel.vue";
import GaugesPanel from "./panels/GaugesPanel.vue";
import KnowledgePanel from "./panels/KnowledgePanel.vue";
import LedgerPanel from "./panels/LedgerPanel.vue";
import MemoriesPanel from "./panels/MemoriesPanel.vue";
import PlacesPanel from "./panels/PlacesPanel.vue";
import ScenePanel from "./panels/ScenePanel.vue";
import TimePanel from "./panels/TimePanel.vue";
import UsagePanel from "./panels/UsagePanel.vue";

const PANELS = [
  ["scene", "Scene"],
  ["cast", "Cast"],
  ["places", "Places"],
  ["time", "Time"],
  ["gauges", "Gauges"],
  ["knowledge", "Knowledge"],
  ["memories", "Memories"],
  ["facts", "Facts"],
  ["arc", "Arc"],
  ["ledger", "Ledger"],
  ["usage", "Usage"],
  ["json", "JSON"],
] as const;
type Panel = (typeof PANELS)[number][0];
const PANEL_KEY = "tavern.panelTab";

const game = useGameStore();
// TASK-051: the Gauges tab only on a game that keeps gauges
const hasGauges = computed(() => Boolean(game.world?.gauges?.defs.length));
const shown = computed(() => PANELS.filter(([k]) => k !== "gauges" || hasGauges.value));
const saved = storageGet<string>(PANEL_KEY, "scene");
const picked = ref<Panel>(PANELS.find(([k]) => k === saved)?.[0] ?? "scene");
const panel = computed<Panel>({
  get: () => (shown.value.some(([k]) => k === picked.value) ? picked.value : "scene"),
  set: (p) => {
    picked.value = p;
  },
});
watch(picked, (p) => {
  storageSet(PANEL_KEY, p);
});
</script>

<template>
  <nav class="tabs">
    <button v-for="[k, label] in shown" :key="k" :class="{ active: panel === k }" @click="panel = k">
      {{ label }}
    </button>
  </nav>
  <div v-if="game.world && game.base">
    <ScenePanel v-if="panel === 'scene'" :world="game.world" />
    <CastPanel
      v-else-if="panel === 'cast'"
      :world="game.world"
      :characters="game.characters"
      :busy="game.busy"
      @make-actor="(cid, brief) => void game.makeActor(cid, brief)"
    />
    <PlacesPanel v-else-if="panel === 'places'" :world="game.world" />
    <TimePanel v-else-if="panel === 'time'" :world="game.world" />
    <GaugesPanel v-else-if="panel === 'gauges'" :world="game.world" />
    <KnowledgePanel v-else-if="panel === 'knowledge'" :world="game.world" :characters="game.characters" />
    <MemoriesPanel v-else-if="panel === 'memories'" :world="game.world" />
    <FactsPanel v-else-if="panel === 'facts'" />
    <ArcPanel v-else-if="panel === 'arc'" :world="game.world" />
    <LedgerPanel v-else-if="panel === 'ledger'" :world="game.world" />
    <UsagePanel v-else-if="panel === 'usage'" />
    <pre v-else>{{ JSON.stringify(game.world, null, 2) }}</pre>
  </div>
</template>
