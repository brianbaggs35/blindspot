<script setup lang="ts">
import { mdiHandBackRightOutline } from "@mdi/js";
import type { Dashboard } from "../../dashboard";
import { formatWhen } from "../../format";

// Steps an agent asked to take that wait for a person to approve or deny them.
defineProps<{ approvals: Dashboard["approvals"] }>();
</script>

<template>
  <v-card class="bs-dash-card" variant="outlined" aria-labelledby="dash-approvals">
    <v-card-title id="dash-approvals" tag="h2" class="d-flex align-center ga-2 text-subtitle-1">
      <v-icon :icon="mdiHandBackRightOutline" aria-hidden="true" />
      Waiting for you
      <v-chip v-if="approvals.total > 0" size="small" color="warning" label>
        {{ approvals.total }}
      </v-chip>
    </v-card-title>
    <v-card-text>
      <p v-if="approvals.total === 0" class="text-body-2 text-medium-emphasis">
        No agent is waiting for an approval.
      </p>
      <ul v-else class="bs-list" aria-label="Approvals waiting">
        <li v-for="one in approvals.items" :key="one.step_id">
          <router-link :to="`/pentests/${one.pentest_id}/agents`">
            {{ one.tool }} for “{{ one.task }}”
          </router-link>
          <span class="text-body-2 text-medium-emphasis">
            {{ one.pentest_name }}, since {{ formatWhen(one.waiting_since) }}
          </span>
        </li>
      </ul>
      <p v-if="approvals.total > approvals.items.length" class="text-body-2 mt-2">
        and {{ approvals.total - approvals.items.length }} more.
      </p>
    </v-card-text>
  </v-card>
</template>
