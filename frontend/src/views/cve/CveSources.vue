<script setup lang="ts">
import { mdiAlertOutline, mdiCheckCircleOutline, mdiPauseCircleOutline } from "@mdi/js";
import type { CveStatus } from "../../api/types";
import { feedWords, sourceWords } from "../../cve";
import { formatWhen } from "../../format";

// How fresh the two downloaded lists are, and whether each service is being asked or has been
// paused after failing. Every state is a word as well as a colour.
defineProps<{ status: CveStatus }>();
</script>

<template>
  <section aria-labelledby="cve-feeds" class="mb-6">
    <h2 id="cve-feeds" class="text-subtitle-1 font-weight-medium mb-2">Downloaded lists</h2>
    <p class="text-body-2 mb-3">
      They are downloaded once a day. When one is older than a day and a half, the CVEs that use it
      say so.
    </p>
    <ul class="bs-list" aria-label="Downloaded lists">
      <li v-for="one in status.feeds" :key="one.name" :data-test="`feed-${one.name}`">
        <v-icon
          :icon="one.stale ? mdiAlertOutline : mdiCheckCircleOutline"
          :color="one.stale ? 'warning' : 'success'"
          aria-hidden="true"
        />
        <span class="font-weight-medium">{{ one.label }}</span>
        <span>{{ one.stale ? "Out of date" : "Up to date" }}</span>
        <span class="text-medium-emphasis">{{ feedWords(one) }}</span>
        <span v-if="one.error" class="text-error" data-test="feed-error">
          The last download failed: {{ one.error }}
        </span>
        <span v-else-if="one.checked_at" class="text-medium-emphasis">
          Checked {{ formatWhen(one.checked_at) }}
        </span>
      </li>
    </ul>
  </section>

  <section aria-labelledby="cve-services" class="mb-6">
    <h2 id="cve-services" class="text-subtitle-1 font-weight-medium mb-2">Services</h2>
    <ul class="bs-list" aria-label="Services">
      <li v-for="one in status.sources" :key="one.name" :data-test="`service-${one.name}`">
        <v-icon
          :icon="one.paused ? mdiPauseCircleOutline : mdiCheckCircleOutline"
          :color="one.paused ? 'warning' : 'success'"
          aria-hidden="true"
        />
        <span class="font-weight-medium">{{ one.name }}</span>
        <span>{{ sourceWords(one.paused) }}</span>
      </li>
    </ul>
  </section>
</template>
