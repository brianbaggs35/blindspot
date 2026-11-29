<script setup lang="ts">
import { mdiShieldBugOutline } from "@mdi/js";
import type { Posture } from "../../dashboard";
import { percent } from "../../dashboard";
import { SEVERITY_CHOICES, SEVERITY_COLORS } from "../../results";

// Open findings by severity: a count and a bar for each, so the numbers are never only a colour.
defineProps<{ posture: Posture }>();
</script>

<template>
  <v-card class="bs-dash-card" variant="outlined" aria-labelledby="dash-posture">
    <v-card-title id="dash-posture" tag="h2" class="d-flex align-center ga-2 text-subtitle-1">
      <v-icon :icon="mdiShieldBugOutline" aria-hidden="true" />
      Open findings
    </v-card-title>
    <v-card-text>
      <p class="text-h3 font-weight-bold" data-test="open-total">{{ posture.open_total }}</p>
      <p class="text-body-2 text-medium-emphasis mb-3">
        {{ posture.fixed }} fixed. Counts new, confirmed and retest-needed findings.
      </p>
      <ul class="bs-bars" aria-label="Open findings by severity">
        <li v-for="level in SEVERITY_CHOICES" :key="level.value">
          <span class="bs-bar-label">{{ level.title }}</span>
          <v-progress-linear
            :model-value="percent(posture.by_severity[level.value], posture.open_total)"
            :color="SEVERITY_COLORS[level.value]"
            height="10"
            rounded
            aria-hidden="true"
          />
          <span class="bs-bar-count">{{ posture.by_severity[level.value] }}</span>
        </li>
      </ul>
    </v-card-text>
  </v-card>
</template>
