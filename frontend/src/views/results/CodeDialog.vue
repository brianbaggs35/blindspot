<script setup lang="ts">
import { ref, watch } from "vue";
import { api, describe } from "../../api/client";
import type { CodeLocation, SourceExcerpt } from "../../api/types";

// The few lines of the imported code around a place a tool pointed to, with secrets hidden by the
// server. It shows what is on this machine; nothing here goes anywhere.
const props = defineProps<{ pentestId: string; location: CodeLocation }>();
const open = defineModel<boolean>({ required: true });

const excerpt = ref<SourceExcerpt | null>(null);
const failure = ref("");
const busy = ref(false);

let latest = 0;
async function load() {
  const place = props.location;
  const mine = ++latest;
  busy.value = true;
  excerpt.value = null;
  failure.value = "";
  try {
    const query = `path=${encodeURIComponent(place.path)}&line=${String(place.line)}&context=4`;
    const found = await api<SourceExcerpt>(
      "GET",
      `/api/pentests/${props.pentestId}/source/excerpt?${query}`,
    );
    if (mine === latest) excerpt.value = found;
  } catch (error) {
    if (mine === latest) failure.value = describe(error);
  } finally {
    if (mine === latest) busy.value = false;
  }
}

function marked(row: number): boolean {
  const place = props.location;
  const number = (excerpt.value?.start ?? 0) + row;
  return number >= place.line && number <= (place.end_line ?? place.line);
}

watch(
  open,
  (isOpen) => {
    if (isOpen) void load();
  },
  { immediate: true },
);
</script>

<template>
  <v-dialog v-model="open" max-width="760" aria-label="The code at this place">
    <v-card :title="`${location.path}:${String(location.line)}`">
      <v-card-text>
        <v-progress-linear v-if="busy" indeterminate aria-label="Loading the code" />
        <v-alert v-if="failure" type="error" variant="tonal" role="alert">{{ failure }}</v-alert>
        <template v-if="excerpt">
          <ol class="bs-code" :start="excerpt.start" aria-label="Lines of code">
            <li
              v-for="(text, row) in excerpt.lines"
              :key="row"
              :class="{ 'bs-marked': marked(row) }"
              :value="excerpt.start + row"
            >
              <code>{{ text }}</code>
            </li>
          </ol>
          <p v-if="excerpt.hidden" class="text-body-2 mt-2">
            Something here looked like a secret, so it is hidden.
          </p>
        </template>
      </v-card-text>
      <v-card-actions>
        <v-spacer />
        <v-btn @click="open = false">Close</v-btn>
      </v-card-actions>
    </v-card>
  </v-dialog>
</template>

<style scoped>
.bs-code {
  border: 1px solid rgb(var(--v-theme-on-surface), 0.2);
  border-radius: 6px;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 0.8rem;
  list-style-position: inside;
  margin: 0;
  padding: 0.5rem 0;
}
.bs-code li {
  overflow-wrap: anywhere;
  padding-inline: 0.75rem;
  white-space: pre-wrap;
}
.bs-code code {
  font: inherit;
}
.bs-marked {
  background: rgb(var(--v-theme-warning), 0.2);
  font-weight: 600;
}
</style>
