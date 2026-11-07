import { defineStore } from "pinia";
import { ref } from "vue";

import { call, client, errorMessage } from "@/api/client";
import type { ModelsStatus } from "@/api/types";

/** Are the planner and writer online? Checked on start, then every minute; `check(true)` forces a fresh check. */
export const useModelsStore = defineStore("models", () => {
  const status = ref<ModelsStatus | null>(null);
  const error = ref<string | null>(null);
  let timer: ReturnType<typeof setInterval> | undefined;

  async function check(refresh = false): Promise<void> {
    try {
      status.value = await call(client.GET("/api/models/status", { params: { query: { refresh } } }));
      error.value = null;
    } catch (e) {
      error.value = errorMessage(e);
    }
  }

  function watch(intervalMs = 60_000): void {
    if (timer !== undefined) return;
    void check();
    timer = setInterval(() => void check(), intervalMs);
  }

  return { status, error, check, watch };
});
