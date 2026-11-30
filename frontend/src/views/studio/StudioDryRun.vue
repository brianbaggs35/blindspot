<script setup lang="ts">
import { ref, watch } from "vue";
import { api, describe } from "../../api/client";
import type { PentestSummary, StudioAgent, StudioDryRun } from "../../api/types";
import { showValue, sourceWord } from "../../studio";

const props = defineProps<{
  agent: StudioAgent;
  pentests: PentestSummary[];
  pentest: string | null;
}>();

const chosen = ref<string | null>(props.pentest);
const result = ref<StudioDryRun | null>(null);
const failure = ref("");
const busy = ref(false);

watch(
  () => [props.agent.id, props.pentest],
  () => {
    chosen.value = props.pentest;
    result.value = null;
    failure.value = "";
  },
);

async function run() {
  busy.value = true;
  failure.value = "";
  try {
    result.value = await api<StudioDryRun>("POST", "/api/agents/studio/dry-run", {
      pentest_id: chosen.value,
      test_id: props.agent.id,
    });
  } catch (error) {
    result.value = null;
    failure.value = describe(error);
  } finally {
    busy.value = false;
  }
}
</script>

<template>
  <section aria-label="Dry run">
    <v-card border>
      <v-card-item
        title="Dry run"
        subtitle="The first request this agent would send on a pentest, with every setting in it. No model is called and no tool runs."
      />
      <v-card-text>
        <p v-if="agent.kind !== 'test'" class="text-body-2">
          Only a test agent asks a model, so only a test agent has a request to show.
        </p>
        <template v-else>
          <v-select
            v-model="chosen"
            :items="pentests.map((one) => ({ title: one.name, value: one.id }))"
            label="Pentest"
            hint="Its scope, rules and methodology are part of the request"
            persistent-hint
            density="comfortable"
            class="bs-pick"
          />
          <v-btn
            class="mt-3"
            color="primary"
            :disabled="!chosen || busy"
            :loading="busy"
            @click="run"
          >
            Show the first request
          </v-btn>
          <v-alert v-if="failure" type="error" variant="tonal" class="mt-3" role="alert">
            {{ failure }}
          </v-alert>
          <div v-if="result" class="mt-4" aria-live="polite">
            <p class="text-body-2 mb-3">{{ result.note }}</p>
            <p class="text-body-2 mb-3">
              Model:
              {{
                result.model.model
                  ? `${result.model.provider ?? ""} ${result.model.model}`
                  : "none chosen"
              }}
              ({{ sourceWord(result.model.source) }}) · temperature
              {{ showValue(result.temperature) }} · {{ result.steps_left }} steps ·
              {{ result.tools.length }} tools
            </p>
            <h3 class="text-subtitle-1">
              System prompt (version {{ result.system_prompt_version }})
            </h3>
            <pre
              class="bs-pre mb-4"
              role="textbox"
              aria-readonly="true"
              aria-multiline="true"
              tabindex="0"
              aria-label="System prompt"
              >{{ result.system_prompt }}</pre>
            <h3 class="text-subtitle-1">First request</h3>
            <pre
              class="bs-pre"
              role="textbox"
              aria-readonly="true"
              aria-multiline="true"
              tabindex="0"
              aria-label="First request"
              >{{ result.first_request }}</pre>
          </div>
        </template>
      </v-card-text>
    </v-card>
  </section>
</template>

<style scoped>
.bs-pick {
  max-width: 28rem;
}
.bs-pre {
  max-height: 24rem;
  overflow: auto;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  font-size: 0.8125rem;
}
</style>
