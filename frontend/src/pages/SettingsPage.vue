<script setup lang="ts">
// TASK-104.5: tavern.toml as a form. Saved, it applies at once (but [server], at the next start); the file keeps its
// comments and whatever the form does not show. A change the engine could not use is refused, and the file kept.
import { computed, onMounted, ref } from "vue";

import { call, client, errorMessage } from "@/api/client";
import type { SettingsForm } from "@/api/types";
import EndpointBox from "@/components/settings/EndpointBox.vue";
import SettingInput from "@/components/settings/SettingInput.vue";
import { useModelsStore } from "@/stores/models";

const form = ref<SettingsForm | null>(null);
const saved = ref("");
const message = ref("");
const error = ref("");
const saving = ref(false);

const aliases = computed(() => (form.value?.models ?? []).map((m) => m.name.trim()).filter(Boolean));
const changed = computed(() => !!form.value && JSON.stringify(form.value) !== saved.value);

function take(f: SettingsForm): void {
  form.value = f;
  saved.value = JSON.stringify(f);
}

onMounted(() => {
  document.title = "Settings — Agentic Tavern";
  call(client.GET("/api/settings")).then(take, (e: unknown) => (error.value = errorMessage(e)));
});

async function save(): Promise<void> {
  if (!form.value) return;
  saving.value = true;
  message.value = error.value = "";
  try {
    take(await call(client.PUT("/api/settings", { body: form.value })));
    message.value = "Saved.";
    void useModelsStore().check(true);
  } catch (e) {
    error.value = errorMessage(e);
  } finally {
    saving.value = false;
  }
}

function revert(): void {
  if (saved.value) form.value = JSON.parse(saved.value) as SettingsForm;
  error.value = "";
}

function addModel(): void {
  if (!form.value) return;
  const template = form.value.models[0]?.fields ?? form.value.planner.fields.filter((f) => f.key !== "use");
  form.value.models.push({
    name: `model-${String(form.value.models.length + 1)}`,
    original: "",
    roles: [],
    fields: template.map((f) => ({ ...f, value: null, is_set: false })),
  });
}
</script>

<template>
  <main class="page settings-page">
    <div class="settings-bar">
      <h2>Settings</h2>
      <span class="muted">{{ form?.path }}</span>
      <span class="sep"></span>
      <span class="muted">{{ message }}</span>
      <button type="button" class="secondary" :disabled="!changed" @click="revert">Undo edits</button>
      <button type="button" class="auto" :disabled="!changed || saving" @click="save">Save</button>
    </div>
    <div v-if="error" class="error-box">{{ error }}</div>
    <div v-if="form?.problem" class="warn">The file as it is cannot be used: {{ form.problem }}</div>
    <template v-if="form">
      <section class="panel">
        <h2>Models</h2>
        <p class="muted">
          Each model is defined once by a name; the planner, the writer and each stage pick one with
          <code>use</code>. Keys are best given as an environment variable (<code>api_key_env</code>).
        </p>
        <EndpointBox
          v-for="(m, i) in form.models"
          :key="i"
          :endpoint="m"
          :aliases="aliases"
          removable
          @remove="form.models.splice(i, 1)"
          @rename="(name) => (m.name = name)"
        />
        <button type="button" class="secondary" @click="addModel">+ Model</button>
      </section>
      <section class="panel">
        <h2>Roles</h2>
        <p class="muted">
          The planner: ingestion and every JSON / decision stage. The writer: the story's prose (without one,
          the planner writes it).
        </p>
        <EndpointBox
          title="Planner"
          :endpoint="form.planner"
          :aliases="aliases"
          :role-fields="form.role_fields"
        />
        <EndpointBox
          title="Writer"
          :endpoint="form.writer"
          :aliases="aliases"
          :role-fields="form.role_fields"
        />
      </section>
      <section v-for="s in form.sections" :key="s.name" class="panel">
        <h2>[{{ s.name }}]</h2>
        <p class="muted">{{ s.hint }}</p>
        <SettingInput v-for="f in s.fields" :key="f.key" v-model="f.value" :field="f" />
      </section>
    </template>
  </main>
</template>
