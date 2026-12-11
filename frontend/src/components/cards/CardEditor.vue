<script setup lang="ts">
// TASK-104.3: the raw card, as SillyTavern stores it, in a form: every text field, the alternate greetings, the lore
// book, the depth prompt, the other extensions as JSON, and the image. Saving writes the card's file; the card's id
// changes with its content, so it is analysed again before its next game.
import { computed, ref, watch } from "vue";
import { useRouter } from "vue-router";

import { call, client, errorMessage, sendFile } from "@/api/client";
import type { CardSaved, RawCard } from "@/api/types";
import { type CardData, type LoreEntry, TEXT_FIELDS, cardData, depthPrompt, splitList } from "@/lib/card";
import { toPng } from "@/lib/image";
import { cardRoute } from "@/router";
import { avatarUrl, useLibraryStore } from "@/stores/library";

const props = defineProps<{ cardId: string; avatar: boolean }>();
const library = useLibraryStore();
const router = useRouter();

type Lore = LoreEntry & { keysText: string };

const raw = ref<RawCard | null>(null);
const data = ref<CardData | null>(null);
const tagsText = ref("");
const depth = ref(depthPrompt({}));
const extText = ref("{}");
const lore = ref<Lore[]>([]);
const original = ref("");
const message = ref("");
const saving = ref(false);
const imageVersion = ref(0);

function load(r: RawCard): void {
  raw.value = r;
  const d = cardData(r);
  data.value = d;
  tagsText.value = d.tags.join(", ");
  depth.value = depthPrompt(d.extensions);
  const rest = { ...d.extensions };
  delete rest.depth_prompt;
  extText.value = JSON.stringify(rest, null, 2);
  lore.value = (d.character_book?.entries ?? []).map((e) => ({ ...e, keysText: (e.keys ?? []).join(", ") }));
  original.value = "";
  original.value = JSON.stringify(build().card);
}

watch(
  () => props.cardId,
  async (id) => {
    raw.value = data.value = null;
    message.value = "";
    try {
      load(await call(client.GET("/api/cards/{card_id}/raw", { params: { path: { card_id: id } } })));
    } catch (e) {
      message.value = errorMessage(e);
    }
  },
  { immediate: true },
);

/** The card to save, or why it cannot be (the extensions are not valid JSON). */
function build(): { card: RawCard | null; error: string } {
  const r = raw.value;
  const d = data.value;
  if (!r || !d) return { card: null, error: "" };
  let ext: Record<string, unknown>;
  try {
    const parsed: unknown = JSON.parse(extText.value || "{}");
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) throw new Error("not a JSON object");
    ext = parsed as Record<string, unknown>;
  } catch (e) {
    return { card: null, error: `Other extensions: ${errorMessage(e)}` };
  }
  if (depth.value.prompt.trim()) ext = { ...ext, depth_prompt: { ...depth.value } };
  const entries = lore.value.map(({ keysText, ...e }) => ({ ...e, keys: splitList(keysText) }));
  const book = d.character_book || entries.length ? { ...(d.character_book ?? {}), entries } : null;
  return {
    card: { ...r, data: { ...d, tags: splitList(tagsText.value), extensions: ext, character_book: book } },
    error: "",
  };
}

const changed = computed(() => !!original.value && JSON.stringify(build().card) !== original.value);

async function afterSave(saved: CardSaved, what: string): Promise<void> {
  await library.refreshCards();
  message.value = what;
  library.status = what;
  if (saved.card_id !== props.cardId) await router.replace(cardRoute(saved.card_id));
  else
    load(
      await call(client.GET("/api/cards/{card_id}/raw", { params: { path: { card_id: saved.card_id } } })),
    );
}

async function save(): Promise<void> {
  const { card: body, error } = build();
  if (!body) {
    message.value = error;
    return;
  }
  saving.value = true;
  message.value = "";
  try {
    const saved = await call(
      client.PUT("/api/cards/{card_id}/raw", { params: { path: { card_id: props.cardId } }, body }),
    );
    await afterSave(saved, "Saved. The card will be analysed again before its next game.");
  } catch (e) {
    message.value = errorMessage(e);
  } finally {
    saving.value = false;
  }
}

async function setImage(ev: Event): Promise<void> {
  const input = ev.target as HTMLInputElement;
  const file = input.files?.[0];
  input.value = "";
  if (!file) return;
  if (changed.value) {
    message.value = "Save or undo your edits before changing the image.";
    return;
  }
  try {
    const png = await toPng(file);
    const saved = await sendFile<CardSaved>(`/api/cards/${encodeURIComponent(props.cardId)}/image`, png);
    imageVersion.value = Date.now();
    await afterSave(saved, "The image is set.");
  } catch (e) {
    message.value = errorMessage(e);
  }
}

const armed = ref(false);
async function remove(): Promise<void> {
  if (!armed.value) {
    armed.value = true;
    setTimeout(() => (armed.value = false), 3000);
    return;
  }
  try {
    await call(client.DELETE("/api/cards/{card_id}", { params: { path: { card_id: props.cardId } } }));
    await library.refreshCards();
    await router.replace({ name: "cards" });
  } catch (e) {
    message.value = errorMessage(e);
  }
}

const download = (format: "png" | "json") =>
  `/api/cards/${encodeURIComponent(props.cardId)}/download?format=${format}`;
const addGreeting = () => data.value?.alternate_greetings.push("");
const addLore = () =>
  lore.value.push({ keysText: "", content: "", name: "", enabled: true, constant: false });
</script>

<template>
  <div v-if="!data" class="empty">{{ message || "Loading…" }}</div>
  <form v-else class="card-editor" autocomplete="off" @submit.prevent="save">
    <div class="editor-bar">
      <button type="submit" class="auto" :disabled="!changed || saving">Save</button>
      <button type="button" class="secondary" :disabled="!changed" @click="raw && load(raw)">
        Undo edits
      </button>
      <a class="button secondary" :href="download('png')" download>⬇ PNG</a>
      <a class="button secondary" :href="download('json')" download>⬇ JSON</a>
      <button type="button" class="secondary" @click="remove">
        {{ armed ? "Confirm delete?" : "Delete" }}
      </button>
      <span class="muted">{{ message }}</span>
    </div>

    <div class="editor-head">
      <div class="image-box">
        <img v-if="avatar" class="card-image" :src="avatarUrl(cardId, imageVersion)" alt="" />
        <div v-else class="card-image empty">no image</div>
        <label class="button secondary" title="PNG, JPEG or WebP (saved as PNG)">
          {{ avatar ? "Change image" : "Set image" }}
          <input type="file" accept="image/png,image/jpeg,image/webp" hidden @change="setImage" />
        </label>
      </div>
      <div class="editor-meta">
        <label>Name <input v-model="data.name" required /></label>
        <div class="row-half">
          <label>Creator <input v-model="data.creator" /></label>
          <label>Version <input v-model="data.character_version" /></label>
        </div>
        <label>Tags <input v-model="tagsText" placeholder="comma-separated" /></label>
        <p class="muted small">{{ raw?.spec }} {{ raw?.spec_version }}</p>
      </div>
    </div>

    <label v-for="[key, hint, rows] in TEXT_FIELDS" :key="key" class="field">
      <span class="field-name">{{ key }}</span> <span class="hint">{{ hint }}</span>
      <textarea v-model="data[key] as string" :rows="rows"></textarea>
    </label>

    <section class="box">
      <h3>Alternate greetings <span class="hint">other openings a game can start from</span></h3>
      <div v-for="(_, i) in data.alternate_greetings" :key="i" class="list-row">
        <textarea v-model="data.alternate_greetings[i]" rows="3"></textarea>
        <button type="button" class="secondary" title="Remove" @click="data.alternate_greetings.splice(i, 1)">
          ✕
        </button>
      </div>
      <button type="button" class="secondary" @click="addGreeting">+ Greeting</button>
    </section>

    <section class="box">
      <h3>Lore book <span class="hint">entries brought in when their keys are mentioned</span></h3>
      <div v-for="(e, i) in lore" :key="i" class="lore-entry">
        <div class="row-half">
          <label>Name <input v-model="e.name" /></label>
          <label>Keys <input v-model="e.keysText" placeholder="comma-separated" /></label>
        </div>
        <textarea v-model="e.content" rows="3"></textarea>
        <div class="lore-flags">
          <label class="check"><input v-model="e.enabled" type="checkbox" /> enabled</label>
          <label class="check"><input v-model="e.constant" type="checkbox" /> always in</label>
          <button type="button" class="secondary" @click="lore.splice(i, 1)">Remove</button>
        </div>
      </div>
      <button type="button" class="secondary" @click="addLore">+ Entry</button>
    </section>

    <section class="box">
      <h3>
        Depth prompt <span class="hint">a note put a few messages from the end of a chat game's history</span>
      </h3>
      <textarea v-model="depth.prompt" rows="3"></textarea>
      <div class="row-half">
        <label>Depth <input v-model.number="depth.depth" type="number" min="0" /></label>
        <label
          >Role
          <select v-model="depth.role">
            <option>system</option>
            <option>user</option>
            <option>assistant</option>
          </select>
        </label>
      </div>
    </section>

    <section class="box">
      <h3>
        Other extensions <span class="hint">JSON; agentic_tavern holds a calendar or gauges set by hand</span>
      </h3>
      <textarea v-model="extText" rows="6" class="mono"></textarea>
    </section>
  </form>
</template>
