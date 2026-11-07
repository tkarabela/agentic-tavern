import { fileURLToPath } from "node:url";

import vue from "@vitejs/plugin-vue";
import { defineConfig } from "vitest/config";

// `npm run dev` serves the GUI on :5173 and forwards the API (with the card avatars) to FastAPI
// (`uv run agentic-tavern`, :8000; set TAVERN_BACKEND for another address).
const backend = process.env.TAVERN_BACKEND ?? "http://127.0.0.1:8000";

export default defineConfig({
  plugins: [vue()],
  resolve: {
    alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) },
  },
  server: {
    proxy: { "/api": backend },
  },
  test: {
    environment: "jsdom",
  },
});
