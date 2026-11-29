<script setup lang="ts">
import { mdiPlus, mdiRadar } from "@mdi/js";
import PageHeader from "../components/PageHeader.vue";
import StateView from "../components/StateView.vue";
import { useDashboard } from "../dashboard";
import { formatWhen } from "../format";
import { useAuthStore } from "../stores/auth";
import ApprovalsCard from "./dashboard/ApprovalsCard.vue";
import CoverageCard from "./dashboard/CoverageCard.vue";
import MissionsCard from "./dashboard/MissionsCard.vue";
import PostureCard from "./dashboard/PostureCard.vue";
import ProblemsCard from "./dashboard/ProblemsCard.vue";
import RecentFindings from "./dashboard/RecentFindings.vue";
import SpendCard from "./dashboard/SpendCard.vue";

// The first page after sign-in: what matters now. One request fills it, and it asks again every
// few seconds while it is on screen (see useDashboard).
const auth = useAuthStore();
const { data, failure, state, retry } = useDashboard();
</script>

<template>
  <v-container fluid>
    <PageHeader title="Overview" subtitle="What matters now, across every pentest.">
      <template v-if="auth.isAdmin" #actions>
        <v-btn color="primary" :prepend-icon="mdiPlus" to="/pentests">New pentest</v-btn>
      </template>
    </PageHeader>
    <StateView
      :state="state"
      title="The overview could not be loaded"
      :message="failure"
      action-label="Try again"
      @action="retry"
    >
      <template v-if="data">
        <v-alert v-if="failure" type="warning" variant="tonal" class="mb-4" role="alert">
          The last refresh failed, so this may be out of date: {{ failure }}
        </v-alert>
        <v-sheet
          v-if="data.pentests.total === 0"
          class="bs-state text-center pa-8 mb-6"
          rounded="lg"
          border
          data-test="welcome"
        >
          <v-icon :icon="mdiRadar" size="48" aria-hidden="true" />
          <h2 class="text-h6 mt-3">Find what you cannot see</h2>
          <p class="text-body-2 text-medium-emphasis mt-1">
            Nothing has been tested yet. Create the first pentest: say what is in scope, confirm you
            have permission, and let the agents start. Only run it against systems you own or have
            written permission to test.
          </p>
          <v-btn
            v-if="auth.isAdmin"
            class="mt-4"
            color="primary"
            :prepend-icon="mdiPlus"
            to="/pentests"
          >
            Create the first pentest
          </v-btn>
          <p v-else class="text-body-2 mt-4">Ask an administrator to create the first pentest.</p>
        </v-sheet>
        <div class="bs-dash">
          <PostureCard :posture="data.posture" />
          <CoverageCard :coverage="data.coverage" />
          <ApprovalsCard :approvals="data.approvals" />
          <MissionsCard :missions="data.missions" />
          <SpendCard :spend="data.spend" />
          <ProblemsCard :problems="data.problems" />
          <RecentFindings :findings="data.recent_findings" class="bs-dash-wide" />
        </div>
        <p class="text-caption text-medium-emphasis mt-4">
          Updated {{ formatWhen(data.generated_at) }}. It refreshes by itself while this page is
          open.
        </p>
      </template>
    </StateView>
  </v-container>
</template>
