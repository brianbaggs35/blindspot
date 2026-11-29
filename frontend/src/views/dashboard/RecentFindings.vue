<script setup lang="ts">
import { mdiBugOutline } from "@mdi/js";
import type { RecentFinding } from "../../dashboard";
import { STATUS_LABELS, label } from "../../findings";
import { formatWhen } from "../../format";
import { SEVERITY_COLORS, SEVERITY_LABELS } from "../../results";

// The findings written last, across every pentest.
defineProps<{ findings: RecentFinding[] }>();
</script>

<template>
  <v-card class="bs-dash-card" variant="outlined" aria-labelledby="dash-recent">
    <v-card-title id="dash-recent" tag="h2" class="d-flex align-center ga-2 text-subtitle-1">
      <v-icon :icon="mdiBugOutline" aria-hidden="true" />
      Latest findings
    </v-card-title>
    <v-card-text>
      <p v-if="findings.length === 0" class="text-body-2 text-medium-emphasis">No findings yet.</p>
      <ul v-else class="bs-list" aria-label="Latest findings">
        <li v-for="one in findings" :key="one.id">
          <v-chip size="small" label variant="tonal" :color="SEVERITY_COLORS[one.severity]">
            {{ SEVERITY_LABELS[one.severity] }}
          </v-chip>
          <router-link :to="`/pentests/${one.pentest_id}/findings/${one.id}`">
            {{ label(one.number) }} {{ one.title }}
          </router-link>
          <span class="text-body-2 text-medium-emphasis">
            {{ one.pentest_name }} · {{ STATUS_LABELS[one.status as keyof typeof STATUS_LABELS] }} ·
            {{ formatWhen(one.created_at) }}
          </span>
        </li>
      </ul>
    </v-card-text>
  </v-card>
</template>
