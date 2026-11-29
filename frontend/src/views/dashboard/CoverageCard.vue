<script setup lang="ts">
import { mdiClipboardCheckOutline } from "@mdi/js";
import { computed } from "vue";
import type { Dashboard } from "../../dashboard";
import { percent, ratio } from "../../dashboard";

// How far the methodology has been worked through, overall and by category.
const props = defineProps<{ coverage: Dashboard["coverage"] }>();
const overall = computed(() => percent(props.coverage.covered, props.coverage.total));
</script>

<template>
  <v-card class="bs-dash-card" variant="outlined" aria-labelledby="dash-coverage">
    <v-card-title id="dash-coverage" tag="h2" class="d-flex align-center ga-2 text-subtitle-1">
      <v-icon :icon="mdiClipboardCheckOutline" aria-hidden="true" />
      Coverage
    </v-card-title>
    <v-card-text>
      <p v-if="coverage.pentests === 0" class="text-body-2 text-medium-emphasis">
        Coverage shows once a pentest is authorized and its tests are being worked through.
      </p>
      <template v-else>
        <p class="text-h3 font-weight-bold" data-test="coverage-overall">{{ overall }}%</p>
        <p class="text-body-2 text-medium-emphasis mb-3">
          {{ ratio(coverage.covered, coverage.total, "test") }} done across {{ coverage.pentests }}
          {{ coverage.pentests === 1 ? "pentest" : "pentests" }}.
        </p>
        <ul class="bs-bars" aria-label="Coverage by category">
          <li v-for="one in coverage.categories" :key="one.id">
            <span class="bs-bar-label">{{ one.name }}</span>
            <v-progress-linear
              :model-value="percent(one.covered, one.total)"
              color="primary"
              height="10"
              rounded
              aria-hidden="true"
            />
            <span class="bs-bar-count">{{ one.covered }}/{{ one.total }}</span>
          </li>
        </ul>
      </template>
    </v-card-text>
  </v-card>
</template>
