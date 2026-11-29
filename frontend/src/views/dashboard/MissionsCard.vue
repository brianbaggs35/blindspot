<script setup lang="ts">
import { mdiRobotOutline } from "@mdi/js";
import type { Dashboard, MissionCard } from "../../dashboard";
import { STATUS_COLORS, STATUS_LABELS } from "../../agents";
import { formatWhen } from "../../format";
import { usd } from "../../providers";

// Missions that are running now, and the last few that ended.
defineProps<{ missions: Dashboard["missions"] }>();

function money(card: MissionCard): string {
  return card.spent_usd === null ? "" : ` · ${usd(card.spent_usd)}`;
}
</script>

<template>
  <v-card class="bs-dash-card" variant="outlined" aria-labelledby="dash-missions">
    <v-card-title id="dash-missions" tag="h2" class="d-flex align-center ga-2 text-subtitle-1">
      <v-icon :icon="mdiRobotOutline" aria-hidden="true" />
      Missions
    </v-card-title>
    <v-card-text>
      <h3 class="text-subtitle-2">Running now</h3>
      <p v-if="missions.running.length === 0" class="text-body-2 text-medium-emphasis mb-2">
        No mission is running.
      </p>
      <ul v-else class="bs-list mb-2" aria-label="Running missions">
        <li v-for="one in missions.running" :key="one.id">
          <router-link :to="`/pentests/${one.pentest_id}/agents`">{{
            one.pentest_name
          }}</router-link>
          <v-chip
            size="small"
            label
            variant="tonal"
            :color="STATUS_COLORS[one.status] ?? 'default'"
          >
            {{ STATUS_LABELS[one.status] ?? one.status }}
          </v-chip>
          <span class="text-body-2 text-medium-emphasis">
            {{ one.started_at ? `since ${formatWhen(one.started_at)}` : "not started"
            }}{{ money(one) }}
          </span>
        </li>
      </ul>
      <h3 class="text-subtitle-2">Recently ended</h3>
      <p v-if="missions.recent.length === 0" class="text-body-2 text-medium-emphasis">
        Nothing has ended yet.
      </p>
      <ul v-else class="bs-list" aria-label="Recent missions">
        <li v-for="one in missions.recent" :key="one.id">
          <router-link :to="`/pentests/${one.pentest_id}/agents`">{{
            one.pentest_name
          }}</router-link>
          <v-chip
            size="small"
            label
            variant="tonal"
            :color="STATUS_COLORS[one.status] ?? 'default'"
          >
            {{ STATUS_LABELS[one.status] ?? one.status }}
          </v-chip>
          <span class="text-body-2 text-medium-emphasis">
            {{ formatWhen(one.finished_at ?? one.updated_at) }}{{ money(one) }}
          </span>
        </li>
      </ul>
    </v-card-text>
  </v-card>
</template>
