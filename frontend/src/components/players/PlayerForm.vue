<script setup lang="ts">
// A player character: their profile (what the engine fits into a card's world) and their portrait.
import { computed, onBeforeUnmount, reactive, ref } from "vue";
import { useRouter } from "vue-router";

import { call, client, errorMessage, putFile } from "@/api/client";
import type { PlayerEntry, PlayerProfile } from "@/api/types";
import { PLAYER_FIELDS, freeSlug, samePlayer, toProfile, trimmed } from "@/lib/player";
import { playerRoute } from "@/router";
import { portraitUrl, useLibraryStore } from "@/stores/library";

const props = defineProps<{ entry: PlayerEntry | null }>();
const library = useLibraryStore();
const router = useRouter();

const form = reactive<PlayerProfile>(toProfile(props.entry?.profile ?? {}));
const message = ref("");
const portraitVersion = ref(0);
const slug = computed(() => props.entry?.slug ?? "");
const changed = computed(() => !props.entry || !samePlayer(props.entry.profile, form));
const portrait = computed(() =>
  props.entry?.portrait
    ? portraitUrl(props.entry.slug, portraitVersion.value || Math.round(props.entry.updated))
    : null,
);

const LABELS: Record<(typeof PLAYER_FIELDS)[number], [string, number]> = {
  name: ["Name", 1],
  pronouns: ["Pronouns", 1],
  appearance: ["Appearance", 2],
  background: ["Background", 3],
  personality: ["Personality", 2],
  motivations: ["Motivations", 2],
  tone_preferences: ["Tone / pacing preferences", 2],
  content_boundaries: ["Content boundaries", 2],
};

const report = (action: () => Promise<void>) => () => {
  message.value = "";
  action().catch((e: unknown) => (message.value = errorMessage(e)));
};

async function save(): Promise<void> {
  const profile = trimmed(form);
  if (!profile.name) {
    message.value = "The player needs a name.";
    return;
  }
  const target =
    slug.value ||
    freeSlug(
      profile.name,
      library.players.map((p) => p.slug),
    );
  await call(client.PUT("/api/players/{slug}", { params: { path: { slug: target } }, body: profile }));
  await library.refreshPlayers();
  library.status = `Saved ${profile.name}.`;
  if (target !== slug.value) await router.replace(playerRoute(target));
}

async function setPortrait(ev: Event): Promise<void> {
  const input = ev.target as HTMLInputElement;
  const file = input.files?.[0];
  input.value = "";
  if (!file || !slug.value) return;
  await putFile(portraitUrl(slug.value), file);
  portraitVersion.value = Date.now();
  await library.refreshPlayers();
}

async function removePortrait(): Promise<void> {
  await call(client.DELETE("/api/players/{slug}/portrait", { params: { path: { slug: slug.value } } }));
  portraitVersion.value = Date.now();
  await library.refreshPlayers();
}

// Delete asks for a second click within 3 s instead of a browser dialog.
const armed = ref(false);
let disarm: ReturnType<typeof setTimeout> | undefined;
async function remove(): Promise<void> {
  if (!armed.value) {
    armed.value = true;
    disarm = setTimeout(() => (armed.value = false), 3000);
    return;
  }
  clearTimeout(disarm);
  armed.value = false;
  await call(client.DELETE("/api/players/{slug}", { params: { path: { slug: slug.value } } }));
  await library.refreshPlayers();
  await router.replace({ name: "players", query: { new: "1" } });
}
onBeforeUnmount(() => {
  clearTimeout(disarm);
});
</script>

<template>
  <section class="panel player-form">
    <h2>{{ entry ? entry.profile.name : "New player" }}</h2>
    <div class="portrait-row">
      <img v-if="portrait" class="avatar portrait" :src="portrait" alt="" />
      <div v-else class="avatar portrait empty">no portrait</div>
      <label
        class="button secondary"
        :class="{ disabled: !entry }"
        :title="entry ? 'PNG, JPEG or WebP' : 'Save the player first'"
      >
        {{ portrait ? "Change portrait" : "Set portrait" }}
        <input
          type="file"
          accept="image/png,image/jpeg,image/webp"
          hidden
          :disabled="!entry"
          @change="(ev) => report(() => setPortrait(ev))()"
        />
      </label>
      <button v-if="portrait" type="button" class="secondary" @click="report(removePortrait)()">
        Remove
      </button>
    </div>
    <form autocomplete="off" @submit.prevent="report(save)()">
      <div class="row-half">
        <label v-for="k in PLAYER_FIELDS.slice(0, 2)" :key="k"
          >{{ LABELS[k][0] }} <input v-model="form[k]" :required="k === 'name'"
        /></label>
      </div>
      <label v-for="k in PLAYER_FIELDS.slice(2)" :key="k"
        >{{ LABELS[k][0] }} <textarea v-model="form[k]" :rows="LABELS[k][1]"></textarea>
      </label>
      <p class="muted small">
        A card is prepared for each player once (step 2 of ingestion); a changed profile is prepared again at
        its next game. The portrait is not part of it.
      </p>
      <div class="form-actions">
        <button type="submit" class="auto" :disabled="!changed">Save</button>
        <button v-if="entry" type="button" class="secondary" @click="report(remove)()">
          {{ armed ? "Confirm delete?" : "Delete" }}
        </button>
        <span class="muted">{{ message }}</span>
      </div>
    </form>
  </section>
</template>
