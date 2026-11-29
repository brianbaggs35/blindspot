<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { describe } from "../../api/client";
import {
  askCheck,
  isHostName,
  missingVariables,
  startCheck,
  type HttpsChoice,
  type SetupOptions,
  type SetupProvider,
} from "../../setup";
import { useJobFollower } from "../../setup-follow";
import JobProgress from "./JobProgress.vue";

// The HTTPS step of the wizard: keep the certificate Blindspot made itself, or get a free one from
// Let's Encrypt by adding a DNS record through the DNS provider's API. The keys are never typed
// here: they are in the container's environment (the .env file), and this only says whether they
// are there, then tests them against Let's Encrypt's staging service.
const props = defineProps<{ options: SetupOptions; code: string; email: string }>();
const choice = defineModel<HttpsChoice>({ required: true });

const { job, failure, follow, clear } = useJobFollower();
const starting = ref(false);
const startFailure = ref("");

const provider = computed<SetupProvider | undefined>(() =>
  props.options.providers.find((one) => one.id === choice.value.provider),
);
const running = computed(() => starting.value || job.value?.status === "running");
const hostProblem = computed(() => {
  const host = choice.value.host.trim();
  if (host === "") return "";
  return isHostName(host) ? "" : "Use a host name in lower case, like blindspot.example.com.";
});
const canCheck = computed(
  () =>
    choice.value.host.trim() !== "" &&
    hostProblem.value === "" &&
    provider.value?.ready === true &&
    !running.value,
);

function change(changes: Partial<HttpsChoice>): void {
  choice.value = { ...choice.value, verified: false, ...changes };
}

// A different host or provider is a different check.
watch(
  () => [choice.value.host, choice.value.provider],
  () => {
    clear();
    startFailure.value = "";
  },
);

async function check(): Promise<void> {
  startFailure.value = "";
  starting.value = true;
  try {
    const first = await startCheck(
      props.code,
      choice.value.host.trim(),
      choice.value.provider,
      props.email,
    );
    follow(first, (id) => askCheck(props.code, id));
  } catch (error) {
    startFailure.value = describe(error);
  } finally {
    starting.value = false;
  }
}

// When the check ends well, remember it.
watch(
  () => job.value?.status,
  (status) => {
    if (status === "succeeded") choice.value = { ...choice.value, verified: true };
  },
);
</script>

<template>
  <div>
    <v-radio-group
      :model-value="choice.mode"
      label="Which certificate should Blindspot use?"
      @update:model-value="change({ mode: $event as HttpsChoice['mode'] })"
    >
      <v-radio
        value="self-signed"
        label="The one Blindspot makes itself (self-signed): browsers will warn once"
      />
      <v-radio
        value="letsencrypt"
        label="A free certificate from Let's Encrypt, so browsers trust it"
        :disabled="!options.available"
      />
    </v-radio-group>
    <p v-if="!options.available" class="text-body-2 text-medium-emphasis">
      The certificate tool is not part of this installation, so only the self-signed certificate can
      be used here.
    </p>

    <div v-if="choice.mode === 'letsencrypt'">
      <v-text-field
        :model-value="choice.host"
        label="Host name for the certificate"
        hint="The name people will type, like blindspot.example.com"
        :error-messages="hostProblem"
        autocomplete="off"
        autocapitalize="none"
        spellcheck="false"
        @update:model-value="change({ host: String($event).trim().toLowerCase() })"
      />
      <v-select
        :model-value="choice.provider"
        :items="options.providers"
        item-title="label"
        item-value="id"
        label="Where your DNS is hosted"
        @update:model-value="change({ provider: String($event) })"
      />
      <div v-if="provider">
        <p class="text-body-2">
          Make a key at: {{ provider.where }}. Put it in the <code>.env</code> file next to
          <code>compose.yaml</code> under these names, then restart Blindspot with
          <code>docker compose up -d</code>:
        </p>
        <ul class="bs-rules text-body-2 mb-2" aria-label="Keys in the environment">
          <li v-for="variable in provider.variables" :key="variable.name">
            <code>{{ variable.name }}</code> ({{ variable.label }}):
            <strong :class="variable.set ? 'text-success' : variable.required ? 'text-error' : ''">
              {{ variable.set ? "found" : variable.required ? "not set" : "not set (optional)" }}
            </strong>
          </li>
        </ul>
        <v-alert
          v-if="missingVariables(provider).length > 0"
          type="warning"
          variant="tonal"
          class="mb-3"
        >
          Still missing: {{ missingVariables(provider).join(", ") }}. After you restart, reload this
          page. If you did not choose the setup code yourself, it is a new one: read it in the log
          again.
        </v-alert>
      </div>
      <v-alert v-if="startFailure" type="error" variant="tonal" class="mb-3" role="alert">
        {{ startFailure }}
      </v-alert>
      <v-btn variant="tonal" :disabled="!canCheck" :loading="running" @click="check">
        Test the keys with Let's Encrypt
      </v-btn>
      <p class="text-body-2 text-medium-emphasis mt-2">
        This is a rehearsal against Let's Encrypt's test service: it adds and removes one DNS record
        and can take a minute or two. Nothing is installed. The real certificate is requested when
        you finish.
      </p>
      <JobProgress v-if="job" :job="job" label="Testing the keys" />
      <v-alert v-if="failure" type="error" variant="tonal" class="mt-3" role="alert">
        {{ failure }}
      </v-alert>
      <v-alert v-if="choice.verified" type="success" variant="tonal" class="mt-3">
        The keys work for {{ choice.host }}.
      </v-alert>
    </div>
  </div>
</template>
