<script setup lang="ts">
import { computed } from "vue";
import { useRoute } from "vue-router";

import TopNav from "@/components/common/TopNav.vue";

const route = useRoute();
/** The game has its own header; every other screen shares the top bar. */
const withNav = computed(() => route.name !== "play");
</script>

<template>
  <TopNav v-if="withNav" />
  <RouterView />
</template>
