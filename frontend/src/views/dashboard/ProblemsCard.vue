<script setup lang="ts">
import { mdiAlertOutline, mdiCheckCircleOutline } from "@mdi/js";
import type { Dashboard } from "../../dashboard";

// Tools that cannot run and providers near their budget, each with where to fix it.
defineProps<{ problems: Dashboard["problems"] }>();
</script>

<template>
  <v-card class="bs-dash-card" variant="outlined" aria-labelledby="dash-problems">
    <v-card-title id="dash-problems" tag="h2" class="d-flex align-center ga-2 text-subtitle-1">
      <v-icon
        :icon="problems.total > 0 ? mdiAlertOutline : mdiCheckCircleOutline"
        aria-hidden="true"
      />
      Tools and providers
    </v-card-title>
    <v-card-text>
      <p class="text-body-2 text-medium-emphasis mb-2">
        {{ problems.tools_ready }} of {{ problems.tools_total }} tools can run;
        {{ problems.providers_enabled }}
        {{ problems.providers_enabled === 1 ? "AI provider is" : "AI providers are" }} switched on.
      </p>
      <p v-if="problems.total === 0" class="text-body-2">Nothing needs attention.</p>
      <ul v-else class="bs-list" aria-label="Problems">
        <li v-for="one in problems.items" :key="one.title">
          <router-link :to="one.href">{{ one.title }}</router-link>
          <span class="text-body-2 text-medium-emphasis">{{ one.detail }}</span>
        </li>
      </ul>
      <p v-if="problems.total > problems.items.length" class="text-body-2 mt-2">
        and {{ problems.total - problems.items.length }} more on the
        <router-link to="/tools">Tools page</router-link>.
      </p>
    </v-card-text>
  </v-card>
</template>
