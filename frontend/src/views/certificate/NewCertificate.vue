<script setup lang="ts">
import { computed, ref } from "vue";
import type { CertificateOverview } from "../../certificate";
import ProviderKeys from "../../components/ProviderKeys.vue";
import { isHostName, looksLikeEmail } from "../../setup";

// Asking Let's Encrypt for a certificate, for the first time or for a different name. It starts
// from what is installed now, or else from what the container was told.
const props = defineProps<{ overview: CertificateOverview; email: string; busy: boolean }>();
const emit = defineEmits<{ issue: [host: string, provider: string, email: string] }>();

const current = props.overview.installed;
const host = ref(current?.host ?? props.overview.host);
const chosen = ref(
  current?.provider ??
    (props.overview.providers.find((one) => one.ready) ?? props.overview.providers[0])?.id ??
    "",
);
const address = ref(current?.email ?? props.email);

const provider = computed(() => props.overview.providers.find((one) => one.id === chosen.value));
const hostProblem = computed(() =>
  host.value === "" || isHostName(host.value)
    ? ""
    : "Use a host name in lower case, like blindspot.example.com.",
);
const addressProblem = computed(() =>
  address.value === "" || looksLikeEmail(address.value) ? "" : "Use an email address.",
);
const canIssue = computed(
  () =>
    props.overview.available &&
    provider.value?.ready === true &&
    isHostName(host.value) &&
    looksLikeEmail(address.value) &&
    !props.busy,
);

function submit(): void {
  if (canIssue.value) emit("issue", host.value, chosen.value, address.value.trim());
}
</script>

<template>
  <v-card border flat class="mb-4">
    <v-card-item>
      <h2 class="text-subtitle-1 font-weight-medium">Issue a new certificate</h2>
    </v-card-item>
    <v-card-text>
      <p class="mb-4">
        Blindspot proves the name is yours by adding a DNS record through your DNS provider, so it
        does not need to be reachable from the internet. It can take a few minutes.
      </p>
      <v-alert v-if="!overview.available" type="warning" variant="tonal" class="mb-3">
        The certificate tool is not part of this installation, so no certificate can be issued here.
      </v-alert>
      <form @submit.prevent="submit">
        <v-text-field
          :model-value="host"
          label="Host name for the certificate"
          hint="The name people will type, like blindspot.example.com"
          :error-messages="hostProblem"
          autocomplete="off"
          autocapitalize="none"
          spellcheck="false"
          @update:model-value="host = String($event).trim().toLowerCase()"
        />
        <v-select
          v-model="chosen"
          :items="overview.providers"
          item-title="label"
          item-value="id"
          label="Where your DNS is hosted"
        />
        <ProviderKeys v-if="provider" :provider="provider" />
        <v-text-field
          v-model="address"
          type="email"
          label="Email for Let's Encrypt"
          hint="Let's Encrypt uses it for notices about the certificate"
          :error-messages="addressProblem"
          autocomplete="email"
        />
        <v-btn type="submit" color="primary" :disabled="!canIssue" :loading="busy">
          Issue certificate
        </v-btn>
      </form>
    </v-card-text>
  </v-card>
</template>
