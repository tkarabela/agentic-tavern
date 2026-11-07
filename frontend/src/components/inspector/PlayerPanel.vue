<script setup lang="ts">
import { onBeforeUnmount, ref } from "vue";

import { errorMessage } from "@/api/client";
import { useInspectorStore } from "@/stores/inspector";

const store = useInspectorStore();

const report = (action: () => Promise<void>) => () => {
  action().catch((e: unknown) => (store.status = errorMessage(e)));
};

// Delete asks for a second click within 3 s instead of a browser dialog.
const deleteArmed = ref(false);
let disarm: ReturnType<typeof setTimeout> | undefined;
function onDelete(): void {
  if (!deleteArmed.value) {
    deleteArmed.value = true;
    disarm = setTimeout(() => (deleteArmed.value = false), 3000);
    return;
  }
  clearTimeout(disarm);
  deleteArmed.value = false;
  report(store.deletePlayer)();
}
onBeforeUnmount(() => {
  clearTimeout(disarm);
});

function onPortrait(ev: Event): void {
  const input = ev.target as HTMLInputElement;
  const file = input.files?.[0];
  input.value = ""; // choosing the same file again still fires a change
  if (file) report(() => store.setPortrait(file))();
}

function onChoose(ev: Event): void {
  const slug = (ev.target as HTMLSelectElement).value;
  report(() => store.choosePlayer(slug))();
}
</script>

<template>
  <section class="panel">
    <h2>Player</h2>
    <div class="player-picker">
      <select title="Saved player identities" :value="store.playerSlug" @change="onChoose">
        <option v-if="!store.savedPlayer" value="">— unsaved player —</option>
        <option v-for="p in store.players" :key="p.slug" :value="p.slug">{{ p.profile.name }}</option>
      </select>
      <button
        type="button"
        class="secondary"
        title="Save the form into the selected identity"
        :disabled="!store.savedPlayer"
        @click="report(() => store.savePlayer(false))()"
      >
        Save
      </button>
      <button
        type="button"
        class="secondary"
        title="Save the form as a new identity"
        @click="report(() => store.savePlayer(true))()"
      >
        Save as new
      </button>
      <button
        type="button"
        class="secondary"
        title="Delete the selected identity (click twice)"
        :disabled="!store.savedPlayer"
        @click="onDelete"
      >
        {{ deleteArmed ? "Confirm?" : "Delete" }}
      </button>
    </div>
    <div class="portrait-row">
      <img v-if="store.portraitUrl" class="avatar portrait" :src="store.portraitUrl" alt="" />
      <div v-else class="avatar portrait empty">no portrait</div>
      <label
        class="button secondary"
        :class="{ disabled: !store.savedPlayer }"
        :title="store.savedPlayer ? 'Choose an image (PNG, JPEG or WebP)' : 'Save the player first'"
      >
        {{ store.portraitUrl ? "Change portrait" : "Set portrait" }}
        <input
          type="file"
          accept="image/png,image/jpeg,image/webp"
          hidden
          :disabled="!store.savedPlayer"
          @change="onPortrait"
        />
      </label>
      <button
        v-if="store.portraitUrl"
        type="button"
        class="secondary"
        title="Remove the portrait"
        @click="report(store.removePortrait)()"
      >
        Remove
      </button>
    </div>
    <form id="player-form" autocomplete="off" @submit.prevent="store.startIngest()">
      <div class="row2">
        <label>Name <input v-model="store.player.name" required /></label>
        <label>Pronouns <input v-model="store.player.pronouns" /></label>
      </div>
      <label>Appearance <textarea v-model="store.player.appearance" rows="2"></textarea></label>
      <label>Background <textarea v-model="store.player.background" rows="3"></textarea></label>
      <label>Personality <textarea v-model="store.player.personality" rows="2"></textarea></label>
      <label>Motivations <textarea v-model="store.player.motivations" rows="2"></textarea></label>
      <label
        >Tone / pacing preferences <textarea v-model="store.player.tone_preferences" rows="2"></textarea>
      </label>
      <label
        >Content boundaries <textarea v-model="store.player.content_boundaries" rows="2"></textarea>
      </label>
      <label class="check">
        <input v-model="store.forceRefresh" type="checkbox" /> Force refresh (ignore cached card analysis)
      </label>
      <button type="submit" :disabled="store.ingesting">Ingest all cards</button>
      <p class="muted run-note">{{ store.runNote }}</p>
    </form>
  </section>
</template>
