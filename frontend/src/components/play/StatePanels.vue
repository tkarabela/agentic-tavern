<script setup lang="ts">
// The world beside the chat: scene, cast, who knows what, the arc, the ledger, the token usage, the raw JSON.
import { ref, watch } from "vue";

import { storageGet, storageSet } from "@/lib/storage";
import { useGameStore } from "@/stores/game";

import ArcPanel from "./panels/ArcPanel.vue";
import CastPanel from "./panels/CastPanel.vue";
import KnowledgePanel from "./panels/KnowledgePanel.vue";
import LedgerPanel from "./panels/LedgerPanel.vue";
import ScenePanel from "./panels/ScenePanel.vue";
import UsagePanel from "./panels/UsagePanel.vue";

const PANELS = [
  ["scene", "Scene"],
  ["cast", "Cast"],
  ["knowledge", "Knowledge"],
  ["arc", "Arc"],
  ["ledger", "Ledger"],
  ["usage", "Usage"],
  ["json", "JSON"],
] as const;
type Panel = (typeof PANELS)[number][0];
const PANEL_KEY = "tavern.panelTab";

const game = useGameStore();
const saved = storageGet<string>(PANEL_KEY, "scene");
const panel = ref<Panel>(PANELS.find(([k]) => k === saved)?.[0] ?? "scene");
watch(panel, (p) => {
  storageSet(PANEL_KEY, p);
});
</script>

<template>
  <nav class="tabs">
    <button v-for="[k, label] in PANELS" :key="k" :class="{ active: panel === k }" @click="panel = k">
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
    <KnowledgePanel v-else-if="panel === 'knowledge'" :world="game.world" :characters="game.characters" />
    <ArcPanel v-else-if="panel === 'arc'" :world="game.world" />
    <LedgerPanel v-else-if="panel === 'ledger'" :world="game.world" />
    <UsagePanel v-else-if="panel === 'usage'" />
    <pre v-else>{{ JSON.stringify(game.world, null, 2) }}</pre>
  </div>
</template>
