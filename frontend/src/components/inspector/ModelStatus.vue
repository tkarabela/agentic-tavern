<script setup lang="ts">
import StatusDot from "@/components/common/StatusDot.vue";
import { useModelsStore } from "@/stores/models";

const models = useModelsStore();
</script>

<template>
  <div class="model-status muted" title="Are the LLM endpoints online?">
    <template v-if="models.error">
      <StatusDot status="error" :message="models.error" />models: {{ models.error }}
    </template>
    <template v-else-if="models.status">
      <template v-if="models.status.models.single_model">
        <StatusDot v-bind="models.status.roles.planner" />{{ models.status.models.planner.model }}
      </template>
      <template v-else>
        <StatusDot v-bind="models.status.roles.planner" />planner: {{ models.status.models.planner.model }} ·
        <StatusDot v-bind="models.status.roles.writer" />writer: {{ models.status.models.writer.model }}
      </template>
    </template>
  </div>
</template>
