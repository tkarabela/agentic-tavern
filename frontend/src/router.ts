import { createRouter, createWebHistory } from "vue-router";

import HomePage from "@/pages/HomePage.vue";

/** TASK-104.6: four screens (the games, the cards, the player characters, the settings) and the game itself.
 * FastAPI serves index.html for each path; a game is `/play?game=<id>`. */
export const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: "/", name: "home", component: HomePage },
    { path: "/cards/:id?", name: "cards", component: () => import("@/pages/CardsPage.vue") },
    { path: "/players/:slug?", name: "players", component: () => import("@/pages/PlayersPage.vue") },
    { path: "/settings", name: "settings", component: () => import("@/pages/SettingsPage.vue") },
    { path: "/play", name: "play", component: () => import("@/pages/PlayPage.vue") },
  ],
});

export const playRoute = (gameId: string) => ({ name: "play", query: { game: gameId } }) as const;
export const cardRoute = (cardId: string) => ({ name: "cards", params: { id: cardId } }) as const;
export const playerRoute = (slug: string) => ({ name: "players", params: { slug } }) as const;
