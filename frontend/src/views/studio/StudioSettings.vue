<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import { api, describe } from "../../api/client";
import type {
  Provider,
  ProviderModel,
  StudioAgent,
  StudioConfig,
  StudioPreview,
} from "../../api/types";
import {
  configOf,
  describeChange,
  draftOf,
  fieldWord,
  levelTitle,
  showValue,
  sourceWord,
  type Draft,
  type Level,
} from "../../studio";

const props = defineProps<{
  agent: StudioAgent;
  config: StudioConfig;
  level: Level;
  methodology: string;
  canEdit: boolean;
}>();
const emit = defineEmits<{ saved: [message: string] }>();

const draft = ref<Draft>(draftOf(props.config.config));
const note = ref("");
const busy = ref(false);
const failure = ref("");
const preview = ref<StudioPreview | null>(null);
const previewed = ref("");
const models = ref<{ title: string; value: string }[]>([]);
const modelsFailed = ref(false);

const base = computed(
  () => `/api/agents/studio/config/${props.level}/${encodeURIComponent(props.config.key)}`,
);
const query = computed(() => `?methodology=${encodeURIComponent(props.methodology)}`);
const wanted = computed(() => configOf(draft.value));
const wantedKey = computed(() => JSON.stringify(wanted.value));
const unchanged = computed(() => wantedKey.value === JSON.stringify(props.config.config));
const canSave = computed(
  () => preview.value?.allowed === true && previewed.value === wantedKey.value && !busy.value,
);
const choices = computed(
  () => props.config.parent_tools ?? props.agent.tools.map((tool) => tool.id),
);

watch(wantedKey, () => {
  failure.value = "";
});

async function loadModels() {
  try {
    const providers = (await api<Provider[]>("GET", "/api/providers")).filter(
      (provider) => provider.enabled,
    );
    const lists = await Promise.all(
      providers.map(async (provider) => ({
        provider,
        models: await api<ProviderModel[]>("GET", `/api/providers/${provider.id}/models`),
      })),
    );
    const found = lists.flatMap(({ provider, models: listed }) =>
      listed
        .filter((model) => model.enabled)
        .map((model) => ({
          title: `${provider.name} ${model.display_name}`,
          value: model.id,
        })),
    );
    models.value = found;
  } catch {
    modelsFailed.value = true;
  }
}
onMounted(() => {
  if (props.canEdit) void loadModels();
});

async function review() {
  busy.value = true;
  failure.value = "";
  try {
    const sent = wantedKey.value;
    preview.value = await api<StudioPreview>("POST", `${base.value}/preview${query.value}`, {
      config: wanted.value,
    });
    previewed.value = sent;
  } catch (error) {
    failure.value = describe(error);
  } finally {
    busy.value = false;
  }
}

async function save() {
  busy.value = true;
  failure.value = "";
  try {
    await api<StudioConfig>("PUT", `${base.value}${query.value}`, {
      config: wanted.value,
      note: note.value,
    });
    emit("saved", "The setting was saved as a new version.");
  } catch (error) {
    failure.value = describe(error);
  } finally {
    busy.value = false;
  }
}
</script>

<template>
  <section aria-label="Settings">
    <v-card border class="mb-4">
      <v-card-item
        title="What is in force"
        subtitle="Each value, and the level it comes from. A lower level can only narrow what a higher one allows."
      />
      <v-table density="comfortable" aria-label="Effective settings">
        <thead>
          <tr>
            <th scope="col">Setting</th>
            <th scope="col">Value</th>
            <th scope="col">Comes from</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="field in agent.effective" :key="field.name">
            <th scope="row">{{ field.label }}</th>
            <td class="bs-value">{{ showValue(field.value) }}</td>
            <td>{{ sourceWord(field.source) }}</td>
          </tr>
        </tbody>
      </v-table>
      <v-card-text>
        <h3 class="text-subtitle-2 mb-1">Levels</h3>
        <ul class="bs-plain">
          <li v-for="layer in agent.layers" :key="layer.level">
            {{ layer.label }}:
            {{
              layer.version === null
                ? "nothing set"
                : `version ${String(layer.version)} is in force`
            }}
          </li>
        </ul>
      </v-card-text>
    </v-card>

    <v-card border>
      <v-card-item
        :title="`Settings for ${levelTitle(level).toLowerCase()}`"
        :subtitle="config.label"
      />
      <v-form @submit.prevent="save">
        <v-card-text>
          <p v-if="!canEdit" class="text-body-2 text-medium-emphasis mb-3">
            Only an administrator can change these.
          </p>
          <v-alert v-if="failure" type="error" variant="tonal" class="mb-4" role="alert">
            {{ failure }}
          </v-alert>
          <div class="bs-fields">
            <v-select
              v-model="draft.tools"
              :items="choices"
              :readonly="!canEdit"
              label="Tools it may ask for"
              hint="Leave empty to keep what the level above allows"
              persistent-hint
              multiple
              chips
              closable-chips
              density="comfortable"
            />
            <v-text-field
              v-model.number="draft.steps_per_test"
              :readonly="!canEdit"
              :label="fieldWord('steps_per_test')"
              hint="1 to 200, and no more than the level above"
              persistent-hint
              type="number"
              min="1"
              max="200"
              density="comfortable"
            />
            <v-text-field
              v-model.number="draft.tokens_per_test"
              :readonly="!canEdit"
              :label="fieldWord('tokens_per_test')"
              hint="No more than the level above"
              persistent-hint
              type="number"
              min="1000"
              density="comfortable"
            />
            <v-text-field
              v-model.number="draft.seconds_per_test"
              :readonly="!canEdit"
              :label="fieldWord('seconds_per_test')"
              hint="No more than the level above"
              persistent-hint
              type="number"
              min="5"
              density="comfortable"
            />
            <v-select
              v-model="draft.model_ref"
              :items="models"
              :readonly="!canEdit"
              label="Model"
              :hint="
                modelsFailed
                  ? 'The models could not be listed'
                  : 'Only a model that is switched on can be chosen'
              "
              persistent-hint
              clearable
              density="comfortable"
            />
            <v-text-field
              v-model.number="draft.temperature"
              :readonly="!canEdit"
              :label="fieldWord('temperature')"
              hint="0 to 1; lower is steadier"
              persistent-hint
              type="number"
              min="0"
              max="1"
              step="0.1"
              density="comfortable"
            />
          </div>
          <v-switch
            v-model="draft.require_approval"
            :readonly="!canEdit"
            :label="fieldWord('require_approval')"
            hint="Turning this on can only add checks; it cannot be turned off below a level that turned it on"
            persistent-hint
            color="primary"
            class="mt-2"
          />
          <v-textarea
            v-model="draft.prompt_addition"
            :readonly="!canEdit"
            :label="fieldWord('prompt_addition')"
            hint="Added after the built-in prompt and the methodology's guidance. It cannot replace them."
            persistent-hint
            rows="3"
            counter="4000"
            class="mt-2"
          />
          <v-text-field
            v-if="canEdit"
            v-model="note"
            label="Note for the version (optional)"
            maxlength="200"
            density="comfortable"
            class="mt-2"
          />

          <div v-if="preview" class="mt-4" aria-live="polite">
            <v-alert
              v-for="item in preview.problems"
              :key="item.field + item.code"
              type="error"
              variant="tonal"
              class="mb-2"
              role="alert"
            >
              {{ item.message }}
            </v-alert>
            <template v-if="previewed === wantedKey">
              <h3 class="text-subtitle-2 mb-1">What saving would change</h3>
              <ul v-if="preview.changes.length > 0" class="bs-plain">
                <li v-for="change in preview.changes" :key="change.field">
                  {{ describeChange(change) }}
                </li>
              </ul>
              <p v-else class="text-body-2">Nothing would change.</p>
            </template>
          </div>
        </v-card-text>
        <v-card-actions v-if="canEdit">
          <v-spacer />
          <v-btn :disabled="busy || unchanged" :loading="busy" @click="review">
            Review the change
          </v-btn>
          <v-btn type="submit" color="primary" variant="flat" :disabled="!canSave">
            Save as a new version
          </v-btn>
        </v-card-actions>
      </v-form>
    </v-card>
  </section>
</template>

<style scoped>
.bs-fields {
  display: grid;
  gap: 1rem;
  grid-template-columns: repeat(auto-fit, minmax(min(16rem, 100%), 1fr));
}
.bs-plain {
  padding-left: 1.25rem;
}
.bs-value {
  overflow-wrap: anywhere;
}
</style>
