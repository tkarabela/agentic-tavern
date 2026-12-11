<script setup lang="ts">
// A model ([models.<name>]) or [planner] / [writer]: its settings, and for the two roles their stages as a table.
import { computed } from "vue";

import type { SettingField, SettingsEndpoint } from "@/api/types";

import RolesTable from "./RolesTable.vue";
import SettingInput from "./SettingInput.vue";

const props = defineProps<{
  endpoint: SettingsEndpoint;
  aliases: string[];
  roleFields?: SettingField[];
  removable?: boolean;
  title?: string;
}>();
const emit = defineEmits<{ remove: []; rename: [name: string] }>();

/** What names a model: beside `use`, these belong in the model's own table. */
const ENDPOINT_KEYS = new Set(["provider", "base_url", "model", "api_key_env", "api_key"]);
const use = computed(() => props.endpoint.fields.find((f) => f.key === "use"));
const fields = computed(() =>
  props.endpoint.fields.filter((f) => f.key !== "use" && !(use.value?.value && ENDPOINT_KEYS.has(f.key))),
);
const choices = computed(() => ["", ...props.aliases]);
</script>

<template>
  <section class="box endpoint">
    <div class="endpoint-head">
      <h3 v-if="title">{{ title }}</h3>
      <label v-else class="inline"
        >Name
        <input
          :value="endpoint.name"
          class="alias-name"
          placeholder="a name of your choosing"
          @input="emit('rename', ($event.target as HTMLInputElement).value)"
      /></label>
      <button v-if="removable" type="button" class="secondary" @click="emit('remove')">Remove model</button>
    </div>
    <SettingInput v-if="use" v-model="use.value" :field="use" :choices="choices" />
    <details :open="!use || !use.value">
      <summary class="muted">
        {{ use && use.value ? `Settings over ${String(use.value)}'s own` : "Endpoint and settings" }}
      </summary>
      <SettingInput v-for="f in fields" :key="f.key" v-model="f.value" :field="f" />
    </details>
    <details v-if="roleFields && endpoint.roles.length" open>
      <summary class="muted">Per stage (each over the settings above; empty: inherited)</summary>
      <RolesTable :rows="endpoint.roles" :fields="roleFields" :aliases="aliases" />
    </details>
  </section>
</template>
