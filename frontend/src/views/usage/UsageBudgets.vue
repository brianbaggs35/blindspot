<script setup lang="ts">
import { mdiAlertOctagonOutline, mdiAlertOutline, mdiCheckCircleOutline } from "@mdi/js";
import { usd } from "../../providers";
import { budgetSentence } from "../../usage";
import type { Budget, BudgetState } from "../../usage";

// Each provider's monthly budget and how much of it is used. The state is written as well as
// coloured, and a warning or an overspend links to where the budget is set.
defineProps<{ budgets: Budget[] }>();

const LOOK: Record<BudgetState, { label: string; color: string; icon: string }> = {
  ok: { label: "Within budget", color: "success", icon: mdiCheckCircleOutline },
  warning: { label: "Close to the limit", color: "warning", icon: mdiAlertOutline },
  over: { label: "Over budget", color: "error", icon: mdiAlertOctagonOutline },
};
</script>

<template>
  <section aria-labelledby="usage-budgets" class="mb-6">
    <h2 id="usage-budgets" class="text-subtitle-1 font-weight-medium mb-3">Budgets this month</h2>
    <v-sheet v-if="budgets.length === 0" border rounded="lg" class="pa-4" data-test="no-budgets">
      <p class="text-body-2">
        No provider has a monthly budget. Set one in
        <router-link to="/ai-providers">AI providers</router-link>
        to be warned at 80% and, with the hard stop on, to stop agents at the limit.
      </p>
    </v-sheet>
    <ul v-else class="bs-list bs-budgets" aria-label="Provider budgets">
      <li v-for="one in budgets" :key="one.provider_id">
        <v-icon :icon="LOOK[one.state].icon" :color="LOOK[one.state].color" aria-hidden="true" />
        <span class="font-weight-medium">{{ one.name }}</span>
        <v-progress-linear
          :model-value="Math.min(100, one.percent)"
          :color="LOOK[one.state].color"
          height="10"
          rounded
          aria-hidden="true"
        />
        <span class="bs-bar-count">
          {{ usd(one.spent_usd) }} of {{ usd(one.budget_usd) }} · {{ LOOK[one.state].label }}
        </span>
      </li>
    </ul>
    <template v-for="one in budgets" :key="`alert-${one.provider_id}`">
      <v-alert
        v-if="one.state !== 'ok'"
        :type="one.state === 'over' ? 'error' : 'warning'"
        variant="tonal"
        class="mt-3"
        :data-test="`budget-alert-${one.state}`"
      >
        {{ budgetSentence(one) }}
        <router-link to="/ai-providers">Change the budget</router-link>
      </v-alert>
    </template>
  </section>
</template>
