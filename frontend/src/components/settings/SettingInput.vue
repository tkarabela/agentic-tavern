<script setup lang="ts">
// One setting of tavern.toml: an input for its kind, its value or (null) its default. `compact`: a table cell, with
// the hint as a tooltip.
import { computed, ref, watch } from "vue";

import type { SettingField } from "@/api/types";

const props = defineProps<{ field: SettingField; compact?: boolean; choices?: string[] }>();
const value = defineModel<unknown>();

function shown(v: unknown): string {
  if (v === null || v === undefined) return "";
  if (typeof v === "string") return v;
  if (typeof v === "number" || typeof v === "boolean") return String(v);
  return JSON.stringify(v);
}
const defaultText = computed(() => {
  const d = props.field.default;
  if (d === null || d === undefined || d === "") return "";
  return Array.isArray(d) ? d.join(", ") || "none" : shown(d);
});
const choices = computed(() => (props.choices ?? props.field.choices).filter((c) => c !== ""));
const unset = computed(() => value.value === null || value.value === undefined);

// json: edited as text, sent as text (the server parses it)
const jsonText = ref("");
watch(
  value,
  (v) => {
    if (props.field.kind === "json" && typeof v !== "string") jsonText.value = v ? JSON.stringify(v) : "";
  },
  { immediate: true },
);

function setNumber(ev: Event): void {
  const t = (ev.target as HTMLInputElement).value.trim();
  if (t === "") value.value = null;
  else value.value = props.field.kind === "int" ? Math.trunc(Number(t)) : Number(t);
}
function setText(ev: Event): void {
  const t = (ev.target as HTMLInputElement).value;
  value.value = t === "" ? null : t;
}
function setList(ev: Event): void {
  const items = (ev.target as HTMLInputElement).value
    .split(",")
    .map((x) => x.trim())
    .filter(Boolean);
  value.value = items.length ? items : null;
}
function toggle(choice: string, on: boolean): void {
  const now = Array.isArray(value.value) ? (value.value as string[]) : [];
  const next = on ? [...now, choice] : now.filter((c) => c !== choice);
  value.value = next;
}
function setJson(ev: Event): void {
  jsonText.value = (ev.target as HTMLTextAreaElement).value;
  value.value = jsonText.value.trim() ? jsonText.value : null;
}
const removeKey = ref(false);
function setSecret(ev: Event): void {
  const t = (ev.target as HTMLInputElement).value;
  removeKey.value = false;
  value.value = t === "" ? null : t;
}
function forget(on: boolean): void {
  removeKey.value = on;
  value.value = on ? "" : null;
}
</script>

<template>
  <div class="setting" :class="{ compact, unset }" :title="compact ? field.hint : undefined">
    <div v-if="!compact" class="setting-label">
      <code>{{ field.key }}</code>
      <span class="hint">{{ field.hint }}</span>
    </div>
    <div class="setting-input">
      <select v-if="field.kind === 'bool'" v-model="value">
        <option :value="null">
          {{ defaultText ? `default (${defaultText === "true" ? "on" : "off"})` : "—" }}
        </option>
        <option :value="true">on</option>
        <option :value="false">off</option>
      </select>
      <select v-else-if="field.kind === 'choice'" v-model="value">
        <option :value="null">{{ defaultText ? `default (${defaultText})` : "—" }}</option>
        <option v-for="c in choices" :key="c" :value="c">{{ c }}</option>
      </select>
      <input
        v-else-if="field.kind === 'int' || field.kind === 'float'"
        type="number"
        :step="field.kind === 'int' ? 1 : 'any'"
        :value="shown(value)"
        :placeholder="defaultText"
        @change="setNumber"
      />
      <template v-else-if="field.kind === 'list' && field.choices.length">
        <label v-for="c in field.choices" :key="c" class="check">
          <input
            type="checkbox"
            :checked="Array.isArray(value) && value.includes(c)"
            @change="toggle(c, ($event.target as HTMLInputElement).checked)"
          />
          {{ c }}
        </label>
      </template>
      <input
        v-else-if="field.kind === 'list'"
        :value="Array.isArray(value) ? value.join(', ') : ''"
        :placeholder="defaultText || 'comma-separated'"
        @change="setList"
      />
      <textarea
        v-else-if="field.kind === 'json'"
        class="mono"
        :rows="compact ? 1 : 2"
        :value="jsonText"
        placeholder="{ }"
        @change="setJson"
      ></textarea>
      <template v-else-if="field.kind === 'secret'">
        <input
          type="password"
          autocomplete="new-password"
          :value="typeof value === 'string' ? value : ''"
          :placeholder="field.is_set ? 'set (type to replace)' : 'not set'"
          @change="setSecret"
        />
        <label v-if="field.is_set" class="check small"
          ><input
            type="checkbox"
            :checked="removeKey"
            @change="forget(($event.target as HTMLInputElement).checked)"
          />
          remove</label
        >
      </template>
      <input v-else :value="shown(value)" :placeholder="defaultText" @change="setText" />
      <button
        v-if="!unset && field.kind !== 'secret'"
        type="button"
        class="reset"
        title="Back to the default (removes the key from the file)"
        @click="value = null"
      >
        ↺
      </button>
    </div>
  </div>
</template>
