<script setup lang="ts">
import { computed } from "vue";

import type { RoleStatus } from "@/api/types";
import { useGameStore } from "@/stores/game";
import { useModelsStore } from "@/stores/models";

import ModelChip from "./ModelChip.vue";

const showInternals = defineModel<boolean>("showInternals", { required: true });
const game = useGameStore();
const models = useModelsStore();

const meta = computed(() => {
  const w = game.world;
  if (w?.mode === "chat") return `chat · turn ${String(w.turn)}`;
  return w
    ? `chapter ${String(w.chapter)} · turn ${String(w.turn)} · scene ${String(w.scene_index + 1)} · ${w.scene.location}`
    : "";
});
/** Are the planner and writer online? A failed status check marks both. */
const status = computed((): { planner?: RoleStatus; writer?: RoleStatus } => {
  if (models.error) {
    const failed: RoleStatus = { status: "error", message: models.error };
    return { planner: failed, writer: failed };
  }
  return models.status?.roles ?? {};
});
const busyText = computed(() =>
  game.connectionError
    ? `⚠ ${game.connectionError}`
    : game.busy
      ? `⏳ ${game.currentStep || "working"}…`
      : "",
);
</script>

<template>
  <header class="topbar">
    <div class="title-row">
      <RouterLink to="/" class="back" title="Back to the inspector">←</RouterLink>
      <img
        v-if="game.world"
        class="avatar small"
        alt=""
        :src="`/api/cards/${encodeURIComponent(game.world.card_id)}/avatar`"
      />
      <h1>{{ game.id ? (game.world?.title ?? "Loading…") : "No game selected" }}</h1>
      <span class="muted">{{ meta }}</span>
    </div>
    <div class="title-row">
      <span v-if="busyText" class="busy">{{ busyText }}</span>
      <span v-if="game.modelsInfo" class="models">
        <ModelChip
          v-if="game.modelsInfo.single_model"
          :info="game.modelsInfo.planner"
          role="planner and writer are the same model"
          :status="status.planner"
        />
        <template v-else>
          <ModelChip
            :info="game.modelsInfo.planner"
            class="role-planner"
            role="planner"
            icon="🧭 "
            :status="status.planner"
          />
          <ModelChip
            :info="game.modelsInfo.writer"
            class="role-writer"
            role="writer"
            icon="✒ "
            :status="status.writer"
          />
        </template>
      </span>
      <button
        type="button"
        class="secondary small-btn"
        title="Copy the game as it stands now into a new game"
        :disabled="!game.world || game.busy"
        @click="game.fork()"
      >
        ⑂ Fork
      </button>
      <label class="check toggle"><input v-model="showInternals" type="checkbox" /> Show internals</label>
    </div>
  </header>
</template>
