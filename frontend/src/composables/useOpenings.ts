import { computed, type Ref, watchEffect } from "vue";

import type { SessionState } from "@/api/types";
import { useInspectorStore } from "@/stores/inspector";

/** A card's openings (first message, then alternate greetings) and which one the next game starts from. */
export function useOpenings(state: Ref<SessionState>, enabled: Ref<boolean>) {
  const store = useInspectorStore();
  const cardId = computed(() => state.value.card_id);
  const card = computed(() => store.cards.find((c) => c.card_id === cardId.value));
  const count = computed(() => (enabled.value ? (card.value?.greetings ?? 1) : 1));

  // the texts come with the card's full data, fetched only for cards that have a choice to make
  watchEffect(() => {
    if (count.value > 1) store.loadRawCard(cardId.value);
  });

  const texts = computed(() => {
    const raw = store.rawCards[cardId.value];
    if (!raw || !card.value) return [];
    const name = card.value.name;
    const player = state.value.player.name;
    return [raw.first_mes, ...raw.alternate_greetings].map((t) =>
      t.replace(/\{\{char\}\}/gi, name).replace(/\{\{user\}\}/gi, player),
    );
  });

  const pick = computed({
    get: () => store.openings[cardId.value] ?? 0,
    set: (i: number) => (store.openings[cardId.value] = i),
  });

  return { count, texts, pick };
}

/** One line of an opening, for a <select> option. */
export function snippet(text: string, max = 70): string {
  const x = text.replace(/\s+/g, " ").trim();
  return x.length > max ? `${x.slice(0, max)}…` : x;
}
