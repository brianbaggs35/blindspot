<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { api, describe } from "../../api/client";
import type { Techniques } from "../../api/types";

// The techniques of the test agents. A technique changes what the model is shown or may ask for;
// scope, risk and permission checks are the same whether it is on or off.
const props = defineProps<{ techniques: Techniques; canEdit: boolean }>();
const emit = defineEmits<{ saved: [message: string] }>();

const MIN_TOKENS = 500;
const MAX_TOKENS = 50_000;

const draft = ref<Techniques>({ ...props.techniques });
const busy = ref(false);
const failure = ref("");

watch(
  () => props.techniques,
  (next) => {
    draft.value = { ...next };
  },
);

const tokens = computed(() => draft.value.history_tokens);
const problem = computed(() =>
  Number.isInteger(tokens.value) && tokens.value >= MIN_TOKENS && tokens.value <= MAX_TOKENS
    ? ""
    : "History shown must be a whole number between 500 and 50000.",
);
const changed = computed(() => JSON.stringify(draft.value) !== JSON.stringify(props.techniques));

async function save() {
  busy.value = true;
  failure.value = "";
  try {
    await api<Techniques>("PUT", "/api/agents/settings/techniques", draft.value);
    emit("saved", "The techniques were saved.");
  } catch (error) {
    failure.value = describe(error);
  } finally {
    busy.value = false;
  }
}
</script>

<template>
  <v-card border class="mb-6" aria-label="Techniques of the test agents">
    <v-card-item
      title="Techniques of the test agents"
      subtitle="What the model is shown and may ask for. The scope and permission checks do not change."
    />
    <v-form @submit.prevent="save">
      <v-card-text>
        <v-alert v-if="failure" type="error" variant="tonal" class="mb-4" role="alert">
          {{ failure }}
        </v-alert>
        <v-switch
          v-model="draft.readback"
          label="Let an agent read an earlier result in more detail"
          hint="Sends more of what a tool found to the model provider than the short account does. It costs a step each time."
          persistent-hint
          color="primary"
          :readonly="!canEdit"
          class="mb-4"
        />
        <v-text-field
          v-model.number="draft.history_tokens"
          label="History shown to the model (tokens)"
          hint="Older steps fold into one line that the agent can read back when the technique above is on"
          persistent-hint
          type="number"
          density="comfortable"
          :min="MIN_TOKENS"
          :max="MAX_TOKENS"
          :readonly="!canEdit"
          :error-messages="problem && canEdit ? [problem] : []"
        />
      </v-card-text>
      <v-card-actions v-if="canEdit">
        <v-spacer />
        <v-btn
          type="submit"
          color="primary"
          variant="flat"
          :loading="busy"
          :disabled="!changed || problem !== ''"
        >
          Save the techniques
        </v-btn>
      </v-card-actions>
    </v-form>
  </v-card>
</template>
