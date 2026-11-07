<script setup lang="ts">
// A state as a coloured chip (st-landed, st-reached, ...; see style.css).
defineProps<{ status: string }>();
</script>

<template>
  <span class="chip" :class="`st-${status}`">{{ status }}</span>
</template>
