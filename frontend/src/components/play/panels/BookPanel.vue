<script setup lang="ts">
// TASK-048.7: a chat game's book: the entries the keeper writes after each reply, which the player can correct
// (an edit locks the entry against the keeper), pin (always sent), lock or delete (never sent, never written again).
// Those in the scene come first and open, then the rest by when they were last seen, closed.
import { computed, reactive, ref } from "vue";

import type { Book, BookEntry } from "@/api/types";
import KvRow from "@/components/common/KvRow.vue";

const props = defineProps<{ book: Book; busy: boolean }>();
const emit = defineEmits<{ change: [entryId: number, changes: Record<string, unknown>] }>();

const showDeleted = ref(false);
const editing = ref<number | null>(null);
const draft = reactive({ about: "", where: "", lately: "" });

const core = computed(() => new Set(props.book.core?.ids ?? []));
const present = computed(() => new Set(props.book.present));
const lastSeen = (e: BookEntry): number => e.seen.at(-1) ?? e.first_turn;
const shown = computed(() =>
  props.book.entries
    .filter((e) => !e.deleted || showDeleted.value)
    .sort(
      (a, b) =>
        Number(present.value.has(b.id)) - Number(present.value.has(a.id)) ||
        Number(b.pinned) - Number(a.pinned) ||
        lastSeen(b) - lastSeen(a),
    ),
);
const deleted = computed(() => props.book.entries.filter((e) => e.deleted).length);

function seen(e: BookEntry): string {
  const last = e.seen.at(-1);
  return last === undefined
    ? `first T${String(e.first_turn)}`
    : `first T${String(e.first_turn)}, last T${String(last)}`;
}

function start(e: BookEntry): void {
  draft.about = e.about;
  draft.where = e.where;
  draft.lately = e.lately;
  editing.value = e.id;
}

function save(e: BookEntry): void {
  emit("change", e.id, { about: draft.about, where: draft.where, lately: draft.lately });
  editing.value = null;
}
</script>

<template>
  <p v-if="!book.entries.length" class="muted">
    The book is empty. After each reply the keeper adds the people, places and things the story names.
  </p>
  <p v-if="book.entries.length" class="muted">
    {{ book.entries.length - deleted }} entries · {{ present.size }} in the scene · {{ core.size }} in the
    core
  </p>
  <details
    v-for="e in shown"
    :key="e.id"
    class="box"
    :class="{ deleted: e.deleted }"
    :open="present.has(e.id) || editing === e.id"
  >
    <summary>
      <b>{{ `${e.name} ` }}</b>
      <span class="chip inferred">{{ e.kind }}</span
      >{{ " " }}
      <span v-if="present.has(e.id)" class="chip">present</span>
      <span v-else-if="e.status !== 'in play'" class="chip inferred">{{ e.status }}</span
      >{{ " " }}
      <span v-if="core.has(e.id)" class="chip" title="in the chapter's core block (World Info, cached)"
        >core</span
      >
      <span v-if="!e.about" class="chip inferred" title="a name only: never sent">stub</span>
      <span v-if="e.pinned" class="chip" title="always sent">pinned</span>
      <span v-if="e.locked" class="chip" title="the keeper does not change its text">locked</span>
      <span v-if="e.deleted" class="chip warn">deleted</span>
    </summary>
    <div v-if="editing === e.id" class="edit-box">
      <label>About <textarea v-model="draft.about" rows="5" /></label>
      <label>Last seen <input v-model="draft.where" type="text" /></label>
      <label>Lately <input v-model="draft.lately" type="text" /></label>
      <div class="edit-actions">
        <button type="button" class="small-btn" :disabled="busy" @click="save(e)">Save and lock</button>
        <button type="button" class="secondary small-btn" @click="editing = null">Cancel</button>
      </div>
    </div>
    <dl v-else class="kv">
      <KvRow v-if="e.aliases.length" label="Also" :text="e.aliases.join(', ')" />
      <KvRow label="About" :text="e.about || '—'" />
      <KvRow v-if="e.where" label="Last seen" :text="e.where" />
      <KvRow v-if="e.lately" label="Lately" :text="e.lately" />
      <KvRow label="Turns" :text="seen(e)" />
    </dl>
    <div v-if="editing !== e.id" class="book-actions">
      <button type="button" class="link-btn" :disabled="busy" @click="start(e)">✎ edit</button>
      <button
        type="button"
        class="link-btn"
        :disabled="busy"
        @click="emit('change', e.id, { pinned: !e.pinned })"
      >
        {{ e.pinned ? "unpin" : "pin" }}
      </button>
      <button
        type="button"
        class="link-btn"
        :disabled="busy"
        @click="emit('change', e.id, { locked: !e.locked })"
      >
        {{ e.locked ? "unlock" : "lock" }}
      </button>
      <button
        type="button"
        class="link-btn"
        :disabled="busy"
        @click="emit('change', e.id, { deleted: !e.deleted })"
      >
        {{ e.deleted ? "restore" : "delete" }}
      </button>
    </div>
  </details>
  <button v-if="deleted" type="button" class="link-btn muted" @click="showDeleted = !showDeleted">
    {{ showDeleted ? "hide" : "show" }} {{ deleted }} deleted
  </button>
</template>

<style scoped>
.kv {
  grid-template-columns: 72px 1fr;
}
.deleted {
  opacity: 0.55;
}
.book-actions {
  display: flex;
  gap: 10px;
  font-size: 0.85em;
}
.edit-box label {
  display: block;
  margin-bottom: 6px;
}
.edit-box textarea,
.edit-box input {
  width: 100%;
}
</style>
