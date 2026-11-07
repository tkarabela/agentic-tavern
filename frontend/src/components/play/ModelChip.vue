<script setup lang="ts">
// A model chip; ⚠ when the server's context is below what the engine's prompts need (it would cut them silently).
import { computed } from "vue";

import type { ModelInfo, RoleStatus } from "@/api/types";
import StatusDot from "@/components/common/StatusDot.vue";

const props = defineProps<{
  info: ModelInfo;
  role: string;
  icon?: string;
  status?: RoleStatus | undefined;
}>();

const tip = computed(() => {
  const m = props.info;
  const ctx = m.context
    ? `context ${m.context.toLocaleString()} tokens (${m.context_source})`
    : "context size unknown (the server does not report it; set context = N in tavern.toml)";
  const low = m.context_low
    ? `\n⚠ below the recommended ${m.recommended_context.toLocaleString()}: prompts get cut or rejected`
    : "";
  return `${props.role} (${m.source})\n${ctx}${low}`;
});
const lowContext = computed(() =>
  props.info.context_low && props.info.context
    ? ` ⚠ ${String(Math.round(props.info.context / 1024))}k ctx`
    : "",
);
</script>

<template>
  <span class="chip" :class="{ 'ctx-low': info.context_low }" :title="tip">
    <StatusDot :status="status?.status" :message="status?.message" />{{ icon }}{{ info.model
    }}{{ lowContext }}
  </span>
</template>
