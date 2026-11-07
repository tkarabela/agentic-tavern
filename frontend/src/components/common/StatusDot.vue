<script setup lang="ts">
import { computed } from "vue";

const props = defineProps<{ status: string | undefined; message?: string | undefined }>();

const TEXT: Record<string, string> = {
  ok: "online",
  auth_error: "credentials rejected",
  unreachable: "unreachable",
  error: "error",
  unknown: "checking…",
};
const state = computed(() => props.status ?? "unknown");
const tip = computed(() => `${TEXT[state.value] ?? state.value}${props.message ? `: ${props.message}` : ""}`);
</script>

<template>
  <span class="status-dot" :class="state" :title="tip"></span>
</template>
