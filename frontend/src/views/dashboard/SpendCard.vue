<script setup lang="ts">
import { mdiCashMultiple } from "@mdi/js";
import type { Dashboard } from "../../dashboard";
import { percent } from "../../dashboard";
import { usd } from "../../providers";

// What the AI providers cost this month, and how each is doing against its budget.
defineProps<{ spend: Dashboard["spend"] }>();
const counts = new Intl.NumberFormat("en-US");
</script>

<template>
  <v-card class="bs-dash-card" variant="outlined" aria-labelledby="dash-spend">
    <v-card-title id="dash-spend" tag="h2" class="d-flex align-center ga-2 text-subtitle-1">
      <v-icon :icon="mdiCashMultiple" aria-hidden="true" />
      AI spend this month
    </v-card-title>
    <v-card-text>
      <p class="text-h3 font-weight-bold" data-test="month-cost">{{ usd(spend.month_cost_usd) }}</p>
      <p class="text-body-2 text-medium-emphasis mb-3">
        {{ usd(spend.today_cost_usd) }} today · {{ counts.format(spend.month_tokens) }} tokens in
        {{ counts.format(spend.month_calls) }} calls
        <template v-if="spend.unpriced_calls > 0">
          ({{ spend.unpriced_calls }} without a known price)
        </template>
      </p>
      <p v-if="spend.providers.length === 0" class="text-body-2">
        No AI provider is connected yet.
        <router-link to="/ai-providers">Add one</router-link>
      </p>
      <ul v-else class="bs-bars" aria-label="Spend by provider">
        <li v-for="one in spend.providers" :key="one.id ?? one.name">
          <span class="bs-bar-label">{{ one.name }}</span>
          <v-progress-linear
            v-if="one.budget_usd !== null"
            :model-value="percent(Number(one.cost_usd), Number(one.budget_usd))"
            :color="Number(one.cost_usd) >= Number(one.budget_usd) ? 'error' : 'primary'"
            height="10"
            rounded
            aria-hidden="true"
          />
          <span v-else class="text-body-2 text-medium-emphasis">no budget</span>
          <span class="bs-bar-count">
            {{ usd(one.cost_usd) }}{{ one.budget_usd !== null ? ` of ${usd(one.budget_usd)}` : "" }}
          </span>
        </li>
      </ul>
    </v-card-text>
  </v-card>
</template>
