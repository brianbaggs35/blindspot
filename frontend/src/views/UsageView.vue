<script setup lang="ts">
import { mdiDownload } from "@mdi/js";
import PageHeader from "../components/PageHeader.vue";
import StateView from "../components/StateView.vue";
import { useAuthStore } from "../stores/auth";
import { RANGES, exportLink, useUsage } from "../usage";
import UsageBudgets from "./usage/UsageBudgets.vue";
import UsageChart from "./usage/UsageChart.vue";
import UsageKpis from "./usage/UsageKpis.vue";
import UsageTable from "./usage/UsageTable.vue";

// What the AI calls used and cost: totals, a cost chart by day, the same figures by provider,
// model, agent and pentest, and the budgets. An administrator can download every call as a CSV.
const auth = useAuthStore();
const { range, data, failure, state, retry } = useUsage();
</script>

<template>
  <v-container fluid>
    <PageHeader
      title="AI usage"
      subtitle="Tokens, speed and estimated cost of every model call, and the budgets that limit them."
    >
      <template #actions>
        <v-btn-toggle
          v-model="range"
          mandatory
          density="comfortable"
          variant="outlined"
          divided
          aria-label="Range"
        >
          <v-btn v-for="days in RANGES" :key="days" :value="days">{{ days }} days</v-btn>
        </v-btn-toggle>
        <v-btn
          v-if="auth.isAdmin"
          :href="exportLink(range)"
          download
          variant="tonal"
          :prepend-icon="mdiDownload"
        >
          Export CSV
        </v-btn>
      </template>
    </PageHeader>
    <StateView
      :state="state"
      title="The usage could not be loaded"
      :message="failure"
      action-label="Try again"
      @action="retry"
    >
      <template v-if="data">
        <v-alert v-if="failure" type="warning" variant="tonal" class="mb-4" role="alert">
          The last refresh failed, so this may be out of date: {{ failure }}
        </v-alert>
        <UsageBudgets :budgets="data.budgets" />
        <UsageKpis :totals="data.totals" :days="data.days" />
        <UsageChart :days="data.by_day" class="mt-6" />
        <UsageTable :summary="data" />
      </template>
    </StateView>
  </v-container>
</template>
