import { createRouter, createWebHistory } from "vue-router";

import InspectorPage from "@/pages/InspectorPage.vue";

/** FastAPI serves index.html for both paths; a game is `/play?game=<id>` (the vanilla GUI's links still work). */
export const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: "/", name: "inspector", component: InspectorPage },
    { path: "/play", name: "play", component: () => import("@/pages/PlayPage.vue") },
  ],
});

export const playRoute = (gameId: string) => ({ name: "play", query: { game: gameId } }) as const;
