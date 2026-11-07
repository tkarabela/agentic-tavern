<script setup lang="ts">
import type { SessionState } from "@/api/types";
import { STAGES, type Stage, stage } from "@/lib/session";
import { useInspectorStore } from "@/stores/inspector";

const store = useInspectorStore();

const avatarUrl = (cardId: string) => `/api/cards/${encodeURIComponent(cardId)}/avatar`;

function dot(s: SessionState | undefined, name: Stage): { status: string; title: string } {
  const st = stage(s, name);
  const status = st?.status ?? "pending";
  return { status, title: `${name}: ${status}${st?.detail ? ` — ${st.detail}` : ""}` };
}
</script>

<template>
  <section class="panel">
    <h2>
      Cards <span class="muted">({{ store.cards.length }})</span>
    </h2>
    <ul class="card-list">
      <li
        v-for="c in store.cards"
        :key="c.card_id"
        :class="{ active: store.selected === c.card_id }"
        @click="store.selected = c.card_id"
      >
        <img v-if="c.avatar" class="avatar" :src="avatarUrl(c.card_id)" alt="" loading="lazy" />
        <div v-else class="avatar"></div>
        <div class="meta">
          <div class="name">{{ c.name }}</div>
          <div class="muted" style="font-size: 11px">
            {{ c.spec }} · {{ c.total_chars.toLocaleString() }} chars
          </div>
          <div class="stages">
            <span
              v-for="name in STAGES"
              :key="name"
              class="dot"
              :class="dot(store.states[c.card_id], name).status"
              :title="dot(store.states[c.card_id], name).title"
              >{{ name }}</span
            >
          </div>
        </div>
      </li>
    </ul>
  </section>
</template>
