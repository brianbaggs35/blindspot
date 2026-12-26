<script setup lang="ts">
import { mdiRefresh } from "@mdi/js";
import { useRouter } from "vue-router";
import PageHeader from "../components/PageHeader.vue";
import StateView from "../components/StateView.vue";
import { formatWhen } from "../format";
import { OVERALL_WORDS, stateLook, useStatus } from "../status";
import { useAuthStore } from "../stores/auth";

// Whether each part of the installation works, and the versions it runs. It asks again every few
// seconds while it is on screen (see useStatus).
const { data, failure, state, checking, refresh } = useStatus();
const router = useRouter();
const auth = useAuthStore();

// A link to a page only administrators may open is left out for everyone else.
function mayOpen(href: string): boolean {
  return auth.isAdmin || router.resolve(href).meta.access !== "admin";
}
</script>

<template>
  <v-container fluid>
    <PageHeader title="Status" subtitle="Every part of this installation, and what it is running.">
      <template #actions>
        <v-btn variant="tonal" :prepend-icon="mdiRefresh" :loading="checking" @click="refresh">
          Check again
        </v-btn>
      </template>
    </PageHeader>
    <StateView
      :state="state"
      title="The status could not be loaded"
      :message="failure"
      action-label="Try again"
      @action="refresh"
    >
      <template v-if="data">
        <v-alert v-if="failure" type="warning" variant="tonal" class="mb-4" role="alert">
          The last check failed, so this may be out of date: {{ failure }}
        </v-alert>
        <p class="text-body-1 mb-1" data-test="overall">{{ OVERALL_WORDS[data.overall] }}</p>
        <p class="text-body-2 text-medium-emphasis mb-4">
          Checked {{ formatWhen(data.checked_at) }}.
        </p>
        <ul class="bs-status-grid mb-6" aria-label="Parts">
          <li v-for="part in data.components" :key="part.id" :data-test="`part-${part.id}`">
            <v-card border flat class="h-100">
              <v-card-item>
                <h2 class="text-subtitle-1 font-weight-medium">{{ part.name }}</h2>
                <template #append>
                  <v-chip :color="stateLook(part.state).color" size="small" variant="tonal">
                    {{ stateLook(part.state).label }}
                  </v-chip>
                </template>
              </v-card-item>
              <v-card-text>
                <p class="mb-2">{{ part.summary }}</p>
                <dl v-if="part.facts.length > 0" class="bs-facts">
                  <template v-for="fact in part.facts" :key="fact.label">
                    <dt class="text-medium-emphasis">{{ fact.label }}</dt>
                    <dd>{{ fact.value }}</dd>
                  </template>
                </dl>
                <router-link
                  v-if="part.href && mayOpen(part.href)"
                  :to="part.href"
                  class="d-inline-block mt-2"
                >
                  Open {{ part.name }}
                </router-link>
              </v-card-text>
            </v-card>
          </li>
        </ul>
        <section aria-labelledby="versions">
          <h2 id="versions" class="text-subtitle-1 font-weight-medium mb-2">Versions</h2>
          <v-table density="compact">
            <thead>
              <tr>
                <th scope="col">Part</th>
                <th scope="col">Version</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="item in data.versions" :key="item.name">
                <th scope="row" class="font-weight-regular">{{ item.name }}</th>
                <td>{{ item.version }}</td>
              </tr>
            </tbody>
          </v-table>
        </section>
      </template>
    </StateView>
  </v-container>
</template>

<style scoped>
.bs-status-grid {
  display: grid;
  gap: 16px;
  grid-template-columns: repeat(auto-fill, minmax(min(300px, 100%), 1fr));
  list-style: none;
  padding: 0;
}

.bs-facts {
  display: grid;
  grid-template-columns: auto 1fr;
  column-gap: 16px;
  row-gap: 4px;
}

.bs-facts dd {
  overflow-wrap: anywhere;
}
</style>
