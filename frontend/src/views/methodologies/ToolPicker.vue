<script setup lang="ts">
import { mdiClose } from "@mdi/js";
import { computed, ref } from "vue";
import type { ToolSummary } from "../../api/types";
import MoveButtons from "../../components/MoveButtons.vue";
import { moved } from "../../methodologies";

// The tools of one test, in the order its agent is to use them.
const props = defineProps<{
  tools: ToolSummary[] | null;
  missing: (id: string) => boolean;
  toolTitle: (id: string) => string;
  whyMissing: (id: string) => string;
}>();
const chosen = defineModel<string[]>({ required: true });

const adding = ref<string | null>(null);
const choices = computed(() =>
  (props.tools ?? [])
    .filter((tool) => !chosen.value.includes(tool.id))
    .map((tool) => ({ value: tool.id, title: `${tool.name} (${tool.id})` })),
);

function add(id: string | null) {
  if (id === null) return;
  chosen.value = [...chosen.value, id];
  adding.value = null;
}

function remove(at: number) {
  chosen.value = chosen.value.filter((_, index) => index !== at);
}
</script>

<template>
  <fieldset class="bs-tools mb-4">
    <legend class="text-subtitle-2">Tools, in the order the agent uses them</legend>
    <ol v-if="chosen.length > 0" class="ps-6 mb-2">
      <li v-for="(id, at) in chosen" :key="id">
        <div class="bs-tool-row">
          <span class="bs-tool-name text-body-2">
            {{ toolTitle(id) }}
            <v-chip v-if="missing(id)" size="x-small" color="warning" class="ms-1">
              Not available
            </v-chip>
            <span v-if="whyMissing(id)" class="d-block text-medium-emphasis">
              {{ whyMissing(id) }}
            </span>
          </span>
          <MoveButtons
            :label="id"
            :first="at === 0"
            :last="at === chosen.length - 1"
            @move="(by) => (chosen = moved(chosen, at, by))"
          />
          <v-btn
            :icon="mdiClose"
            size="small"
            variant="text"
            :aria-label="`Remove ${id}`"
            @click="remove(at)"
          />
        </div>
      </li>
    </ol>
    <p v-else class="text-body-2 text-medium-emphasis mb-2">No tool chosen.</p>
    <v-autocomplete
      :model-value="adding"
      :items="choices"
      label="Add a tool"
      hide-details
      @update:model-value="add"
    />
  </fieldset>
</template>

<style scoped>
.bs-tools {
  border: 0;
}
.bs-tool-row {
  display: flex;
  align-items: center;
  gap: 0.25rem;
}
.bs-tool-name {
  flex: 1;
  min-width: 0;
  overflow-wrap: anywhere;
}
</style>
