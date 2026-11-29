<script setup lang="ts">
import { computed, ref } from "vue";
import { api, describe } from "../../api/client";
import type { StudioChange, StudioConfig } from "../../api/types";
import ConfirmDialog from "../../components/ConfirmDialog.vue";
import { formatWhen } from "../../format";
import { describeChange, type Level } from "../../studio";

const props = defineProps<{
  config: StudioConfig;
  level: Level;
  methodology: string;
  canEdit: boolean;
}>();
const emit = defineEmits<{ saved: [message: string] }>();

const older = ref<number | null>(null);
const newer = ref<number | null>(null);
const changes = ref<StudioChange[] | null>(null);
const failure = ref("");
const asking = ref<number | null>(null);
const open = ref(false);

const numbers = computed(() => [0, ...props.config.versions.map((one) => one.version)]);
const base = computed(
  () => `/api/agents/studio/config/${props.level}/${encodeURIComponent(props.config.key)}`,
);
const query = computed(() => `methodology=${encodeURIComponent(props.methodology)}`);

// A choice made quickly must not show the answer to an older one.
let latest = 0;
async function compare() {
  if (older.value === null || newer.value === null) return;
  const mine = ++latest;
  failure.value = "";
  try {
    const found = await api<StudioChange[]>(
      "GET",
      `${base.value}/compare?${query.value}&older=${String(older.value)}&newer=${String(newer.value)}`,
    );
    if (mine === latest) changes.value = found;
  } catch (error) {
    if (mine === latest) {
      failure.value = describe(error);
    }
  }
}

function ask(version: number) {
  asking.value = version;
  open.value = true;
}

async function rollBack() {
  await api<StudioConfig>("POST", `${base.value}/rollback?${query.value}`, {
    version: asking.value,
    note: "",
  });
  emit("saved", `Version ${String(asking.value)} is in force again, as a new version.`);
}

function word(version: number): string {
  return version === 0 ? "Nothing set" : `Version ${String(version)}`;
}
</script>

<template>
  <section aria-label="Versions">
    <v-card border class="mb-4">
      <v-card-item
        title="Versions"
        subtitle="Every save adds a version. The newest is in force; nothing is ever overwritten."
      />
      <v-card-text v-if="config.versions.length === 0">
        Nothing has been set at this level yet.
      </v-card-text>
      <v-list v-else lines="two" aria-label="Versions of this setting">
        <v-list-item v-for="one in config.versions" :key="one.version">
          <v-list-item-title>
            Version {{ one.version }}
            <v-chip v-if="one.active" size="x-small" color="primary" class="ml-2">In force</v-chip>
            <v-chip v-if="one.rolled_back_from" size="x-small" class="ml-2">
              Copy of version {{ one.rolled_back_from }}
            </v-chip>
          </v-list-item-title>
          <v-list-item-subtitle class="text-wrap">
            {{ one.created_at ? formatWhen(one.created_at) : "" }}
            {{ one.created_by ? `by ${one.created_by}` : "" }}
            {{ one.note ? `· ${one.note}` : "" }}
          </v-list-item-subtitle>
          <template v-if="canEdit && !one.active" #append>
            <v-btn size="small" variant="text" @click="ask(one.version)">
              Roll back to version {{ one.version }}
            </v-btn>
          </template>
        </v-list-item>
      </v-list>
    </v-card>

    <v-card border>
      <v-card-item title="Compare" subtitle="What differs between two versions" />
      <v-card-text>
        <div class="bs-compare">
          <v-select
            v-model="older"
            :items="numbers.map((one) => ({ title: word(one), value: one }))"
            label="From"
            density="comfortable"
            hide-details
            @update:model-value="compare"
          />
          <v-select
            v-model="newer"
            :items="numbers.map((one) => ({ title: word(one), value: one }))"
            label="To"
            density="comfortable"
            hide-details
            @update:model-value="compare"
          />
        </div>
        <v-alert v-if="failure" type="error" variant="tonal" class="mt-3" role="alert">
          {{ failure }}
        </v-alert>
        <div v-if="changes" class="mt-3" aria-live="polite">
          <ul v-if="changes.length > 0" class="bs-plain">
            <li v-for="change in changes" :key="change.field">{{ describeChange(change) }}</li>
          </ul>
          <p v-else class="text-body-2">These two are the same.</p>
        </div>
      </v-card-text>
    </v-card>

    <ConfirmDialog
      v-model="open"
      title="Roll back"
      :message="`Version ${String(asking)} will be added again as the newest version, and checked like any new setting. Nothing is deleted.`"
      confirm-label="Roll back"
      :action="rollBack"
    />
  </section>
</template>

<style scoped>
.bs-compare {
  display: grid;
  gap: 1rem;
  grid-template-columns: repeat(auto-fit, minmax(min(14rem, 100%), 1fr));
}
.bs-plain {
  padding-left: 1.25rem;
}
</style>
