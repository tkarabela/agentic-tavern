<script setup lang="ts">
import { computed } from "vue";

import { markdown } from "@/lib/markdown";

const props = defineProps<{ text: string }>();
// markdown() escapes the text before adding its own tags, so v-html is safe here.
const html = computed(() => markdown(props.text));
</script>

<template>
  <!-- eslint-disable-next-line vue/no-v-html -- markdown() escapes the input first -->
  <div v-html="html"></div>
</template>
