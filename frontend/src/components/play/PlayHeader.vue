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
/** TASK-104.4: the story as a file. */
const downloadUrl = (format: "md" | "jsonl") =>
  `/api/games/${encodeURIComponent(game.id ?? "")}/download?format=${format}`;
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
      <RouterLink to="/" class="back" title="Back to the games">←</RouterLink>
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
      <button
        v-if="game.busy"
        type="button"
        class="secondary small-btn"
        title="Stop it: the game goes back to where it was before"
        @click="game.cancel()"
      >
        ✕ Cancel
      </button>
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
      <details v-if="game.id" class="download">
        <summary class="button secondary small-btn" title="Save the story as a file">⬇ Download</summary>
        <div class="download-menu">
          <a :href="downloadUrl('md')" download>Markdown (.md)</a>
          <a :href="downloadUrl('jsonl')" download>SillyTavern chat (.jsonl)</a>
        </div>
      </details>
      <label class="check toggle" title="The pipeline's steps in the chat, and the state panel beside it"
        ><input v-model="showInternals" type="checkbox" /> Show internals</label
      >
    </div>
  </header>
</template>
