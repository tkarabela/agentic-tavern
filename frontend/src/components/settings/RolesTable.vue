<script setup lang="ts">
// [planner.roles.<stage>] / [writer.roles.<stage>]: a row per stage, a column per setting. An empty cell inherits.
import type { RoleRow, SettingField } from "@/api/types";

import SettingInput from "./SettingInput.vue";

defineProps<{ rows: RoleRow[]; fields: SettingField[]; aliases: string[] }>();

const used = (row: RoleRow) =>
  Object.values(row.values).some((v) => v !== null && v !== undefined && v !== "");
</script>

<template>
  <div class="roles-wrap">
    <table class="roles-table">
      <thead>
        <tr>
          <th>Stage</th>
          <th v-for="f in fields" :key="f.key" :title="f.hint">{{ f.key }}</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in rows" :key="row.stage" :class="{ used: used(row) }">
          <td class="stage-cell">
            <code>{{ row.stage }}</code>
            <div class="hint">{{ row.hint }}</div>
          </td>
          <td v-for="f in fields" :key="f.key">
            <SettingInput
              v-model="row.values[f.key]"
              :field="f"
              compact
              :choices="f.key === 'use' ? ['', ...aliases] : undefined"
            />
          </td>
        </tr>
      </tbody>
    </table>
  </div>
</template>
