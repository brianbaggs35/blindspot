<script setup lang="ts">
import { computed } from "vue";
import type { CertificateOverview } from "../../certificate";
import { formatWhen } from "../../format";

// The certificate Blindspot got and installed, with a way to renew it right away.
const props = defineProps<{ overview: CertificateOverview; busy: boolean }>();
defineEmits<{ renew: [] }>();

const installed = computed(() => props.overview.installed);
const provider = computed(() =>
  props.overview.providers.find((one) => one.id === installed.value?.provider),
);
const canRenew = computed(
  () => props.overview.available && provider.value?.ready === true && !props.busy,
);
function left(days: number): string {
  if (days < 0) return "It has expired.";
  return days === 1 ? "1 day left." : `${String(days)} days left.`;
}
</script>

<template>
  <v-card border flat class="mb-4">
    <v-card-item>
      <h2 class="text-subtitle-1 font-weight-medium">Current certificate</h2>
    </v-card-item>
    <v-card-text>
      <v-alert v-if="overview.own_certificate" type="info" variant="tonal" class="mb-3">
        Your own certificate is in the certs folder, so Blindspot serves that one. A certificate
        made here is saved, but not used until yours is taken away.
      </v-alert>
      <template v-if="installed">
        <dl class="bs-facts">
          <dt class="text-medium-emphasis">Host name</dt>
          <dd>{{ installed.host }}</dd>
          <dt class="text-medium-emphasis">DNS provider</dt>
          <dd>{{ provider?.label ?? installed.provider }}</dd>
          <dt class="text-medium-emphasis">Account email</dt>
          <dd>{{ installed.email }}</dd>
          <dt class="text-medium-emphasis">Issued</dt>
          <dd>{{ formatWhen(installed.issued_at) }}</dd>
          <dt class="text-medium-emphasis">Expires</dt>
          <dd>{{ formatWhen(installed.expires_at) }}. {{ left(installed.days_left) }}</dd>
        </dl>
        <v-btn
          class="mt-3"
          variant="tonal"
          :disabled="!canRenew"
          :loading="busy"
          @click="$emit('renew')"
        >
          Renew now
        </v-btn>
        <p v-if="provider && !provider.ready" class="text-body-2 text-medium-emphasis mt-2">
          Renewing needs the keys for {{ provider.label }}, which are not set any more.
        </p>
      </template>
      <p v-else>
        Blindspot has not got a certificate from Let's Encrypt yet. Until it has one, browsers warn
        about the certificate it made itself.
      </p>
    </v-card-text>
  </v-card>
</template>

<style scoped>
.bs-facts {
  display: grid;
  grid-template-columns: auto 1fr;
  column-gap: 16px;
  row-gap: 4px;
}

.bs-facts dd {
  overflow-wrap: anywhere;
}
</style>
