<script setup lang="ts">
import { mdiArrowDown, mdiArrowUp } from "@mdi/js";

// The two buttons that move one entry of an ordered list.
defineProps<{
  label: string;
  first: boolean;
  last: boolean;
  disabled?: boolean;
  size?: "small" | "x-small";
}>();
defineEmits<{ move: [by: -1 | 1] }>();
</script>

<template>
  <v-btn
    :icon="mdiArrowUp"
    :size="size ?? 'small'"
    variant="text"
    :disabled="disabled || first"
    :aria-label="`Move ${label} earlier`"
    @click="$emit('move', -1)"
  />
  <v-btn
    :icon="mdiArrowDown"
    :size="size ?? 'small'"
    variant="text"
    :disabled="disabled || last"
    :aria-label="`Move ${label} later`"
    @click="$emit('move', 1)"
  />
</template>
