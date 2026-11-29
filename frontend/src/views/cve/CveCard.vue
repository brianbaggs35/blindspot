<script setup lang="ts">
import { mdiAlertOutline, mdiOpenInNew } from "@mdi/js";
import type { Cve } from "../../api/types";
import { cvssLook, epssWords, kevWords, nvdLink, share, unknownWords } from "../../cve";
import { formatWhen } from "../../format";

// One CVE: its CVSS score and severity, whether it is known to be exploited (CISA KEV), the chance
// it will be (EPSS), what it is, and, when something shown is old or missing, why. The severity
// and the exploitation are written as well as coloured.
defineProps<{ cve: Cve }>();
defineEmits<{ remove: [] }>();
</script>

<template>
  <v-card border class="mb-3" :data-test="`cve-${cve.id}`">
    <v-card-text>
      <div class="d-flex flex-wrap align-center ga-2">
        <a
          :href="nvdLink(cve.id)"
          rel="noopener noreferrer"
          target="_blank"
          class="text-subtitle-1 font-weight-medium"
        >
          {{ cve.id }}<v-icon :icon="mdiOpenInNew" size="small" class="ml-1" aria-hidden="true" />
          <span class="sr-only"> (opens in a new tab)</span>
        </a>
        <v-chip
          v-if="cve.cvss"
          :color="cvssLook(cve.cvss.severity).color"
          label
          variant="tonal"
          data-test="cvss"
        >
          CVSS {{ cve.cvss.score.toFixed(1) }} · {{ cvssLook(cve.cvss.severity).label }}
        </v-chip>
        <v-chip v-if="cve.kev" color="error" label variant="tonal" data-test="kev">
          Exploited in the wild
        </v-chip>
        <v-chip v-if="cve.epss" label variant="outlined" data-test="epss">
          EPSS {{ share(cve.epss.score) }}
        </v-chip>
        <v-chip v-if="cve.stale" color="warning" label variant="tonal" data-test="stale">
          Out of date
        </v-chip>
        <v-spacer />
        <slot name="actions" />
      </div>

      <p v-if="cve.known" class="bs-text mt-2">
        {{ cve.description || "No description." }}
      </p>
      <p v-else class="bs-text mt-2 text-medium-emphasis" data-test="unknown">
        {{ unknownWords(cve) }}
      </p>

      <dl v-if="cve.known" class="bs-facts mt-2">
        <template v-if="cve.cvss">
          <dt>Vector</dt>
          <dd>{{ cve.cvss.vector }}</dd>
        </template>
        <template v-if="cve.epss">
          <dt>Exploit chance</dt>
          <dd>{{ epssWords(cve.epss) }}</dd>
        </template>
        <template v-if="cve.kev">
          <dt>CISA KEV</dt>
          <dd>
            {{ kevWords(cve.kev) }} {{ cve.kev.action }}
            <template v-if="cve.kev.ransomware"> Used in ransomware campaigns.</template>
          </dd>
        </template>
        <template v-if="cve.published">
          <dt>Published</dt>
          <dd>{{ formatWhen(cve.published) }}</dd>
        </template>
        <template v-if="cve.source">
          <dt>From</dt>
          <dd>{{ cve.source === "nvd" ? "NVD" : "CIRCL" }}, {{ formatWhen(cve.fetched_at) }}</dd>
        </template>
      </dl>

      <v-alert
        v-if="cve.known && cve.notes.length > 0"
        type="warning"
        variant="tonal"
        density="compact"
        class="mt-3"
        :icon="mdiAlertOutline"
        data-test="notes"
      >
        <p v-for="note in cve.notes" :key="note">{{ note }}</p>
      </v-alert>
    </v-card-text>
  </v-card>
</template>
