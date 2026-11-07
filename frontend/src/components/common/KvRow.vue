<script setup lang="ts">
// One row of a <dl class="kv">: the label, then the slot (or `text`, keeping its line breaks); a dash when empty.
defineProps<{ label: string; text?: string | null }>();
</script>

<template>
  <dt>{{ label }}</dt>
  <dd v-if="$slots.default"><slot /></dd>
  <dd v-else-if="text" class="nl">{{ text }}</dd>
  <dd v-else><span class="muted">—</span></dd>
</template>
