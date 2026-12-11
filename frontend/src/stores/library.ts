import { defineStore } from "pinia";
import { ref } from "vue";

import { call, client } from "@/api/client";
import type { CardSummary, GameSummary, PlayerEntry } from "@/api/types";

/** What every screen lists: the cards, the saved players, the games; and the status line of the top bar. */
export const useLibraryStore = defineStore("library", () => {
  const status = ref("");
  const cards = ref<CardSummary[]>([]);
  const cardErrors = ref<Record<string, string>>({});
  const players = ref<PlayerEntry[]>([]);
  const games = ref<GameSummary[] | null>(null);

  async function refreshCards(): Promise<void> {
    const loaded = await call(client.GET("/api/cards"));
    cards.value = loaded.cards;
    cardErrors.value = loaded.errors;
  }

  async function refreshPlayers(): Promise<void> {
    players.value = await call(client.GET("/api/players"));
  }

  async function refreshGames(): Promise<void> {
    games.value = await call(client.GET("/api/games"));
  }

  const cardName = (cardId: string): string => cards.value.find((c) => c.card_id === cardId)?.name ?? "";

  return {
    status,
    cards,
    cardErrors,
    players,
    games,
    refreshCards,
    refreshPlayers,
    refreshGames,
    cardName,
  };
});

export const avatarUrl = (cardId: string, version = 0): string =>
  `/api/cards/${encodeURIComponent(cardId)}/avatar${version ? `?v=${String(version)}` : ""}`;
export const portraitUrl = (slug: string, version = 0): string =>
  `/api/players/${encodeURIComponent(slug)}/portrait${version ? `?v=${String(version)}` : ""}`;
