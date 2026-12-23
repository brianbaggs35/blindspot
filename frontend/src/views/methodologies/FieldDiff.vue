<script setup lang="ts">
import { computed } from "vue";
import type { DiffValue, FieldChange } from "../../api/types";
import { fieldLabel, markedItems, type MarkedItem } from "../../methodologies";

// One value that an update changes: what it says now, and what it will say.
const props = defineProps<{ change: FieldChange; kind: "added" | "removed" | "changed" }>();

interface Side {
  title: string;
  sign: string;
  items: MarkedItem[] | null;
  text: string;
}

function side(title: string, sign: string, value: DiffValue, other: DiffValue): Side {
  if (Array.isArray(value)) {
    const items = markedItems(value, Array.isArray(other) ? other : []);
    return { title, sign, items: items.length > 0 ? items : null, text: "None" };
  }
  return { title, sign, items: null, text: value ?? "Not set" };
}

const sides = computed(() => {
  const { before, after } = props.change;
  if (props.kind === "added") return [side("Added", "+", after, before)];
  if (props.kind === "removed") return [side("Removed", "−", before, after)];
  return [side("Now", "−", before, after), side("After the update", "+", after, before)];
});
</script>

<template>
  <div class="mb-3">
    <h4 class="text-subtitle-2">{{ fieldLabel(change.field) }}</h4>
    <div class="bs-sides">
      <div v-for="one in sides" :key="one.title" class="bs-side" :data-side="one.title">
        <p class="text-caption text-medium-emphasis">{{ one.title }}</p>
        <ol v-if="one.items" class="ps-6 text-body-2">
          <li
            v-for="(item, at) in one.items"
            :key="at"
            :class="{ 'font-weight-bold': item.marked }"
          >
            <span v-if="item.marked" :aria-label="one.sign === '+' ? 'new' : 'gone'">
              {{ one.sign }}
            </span>
            {{ item.text }}
          </li>
        </ol>
        <p v-else class="bs-text text-body-2">{{ one.text }}</p>
      </div>
    </div>
  </div>
</template>

<style scoped>
.bs-sides {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(15rem, 100%), 1fr));
  gap: 0.75rem;
}
.bs-side {
  min-width: 0;
  overflow-wrap: anywhere;
  border: thin solid rgba(var(--v-border-color), var(--v-border-opacity));
  border-radius: 4px;
  padding: 0.5rem;
}
.bs-text {
  white-space: pre-wrap;
}
</style>
