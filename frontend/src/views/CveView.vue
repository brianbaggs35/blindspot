<script setup lang="ts">
import { mdiDownload, mdiKeyOutline } from "@mdi/js";
import { ref } from "vue";
import PageHeader from "../components/PageHeader.vue";
import StateView from "../components/StateView.vue";
import { useCveStatus } from "../cve";
import { useAuthStore } from "../stores/auth";
import CveLookup from "./cve/CveLookup.vue";
import CveMatchForm from "./cve/CveMatchForm.vue";
import CveSources from "./cve/CveSources.vue";
import NvdKeyDialog from "./cve/NvdKeyDialog.vue";

// Where the CVE data comes from: the lists that are downloaded daily, the services that are asked,
// the optional NVD key, and a way to look a CVE up by id or by product and version.
const auth = useAuthStore();
const { status, failure, state, working, retry, download, saveKey } = useCveStatus();
const keying = ref(false);
</script>

<template>
  <v-container>
    <PageHeader
      title="CVE data"
      subtitle="Public vulnerability data (NVD, CISA KEV, EPSS, OSV, CIRCL), kept here so it works offline."
    >
      <template #actions>
        <template v-if="auth.isAdmin">
          <v-btn
            variant="tonal"
            :prepend-icon="mdiKeyOutline"
            :disabled="status === null"
            @click="keying = true"
          >
            NVD key
          </v-btn>
          <v-btn
            color="primary"
            variant="flat"
            :prepend-icon="mdiDownload"
            :loading="working"
            @click="download"
          >
            Download now
          </v-btn>
        </template>
      </template>
    </PageHeader>
    <StateView
      :state="state"
      title="The CVE data could not be loaded"
      :message="failure"
      action-label="Try again"
      @action="retry"
    >
      <template v-if="status">
        <v-alert v-if="failure" type="error" variant="tonal" class="mb-4" role="alert">
          {{ failure }}
        </v-alert>
        <p class="text-body-2 mb-4" data-test="key-state">
          <template v-if="status.nvd_key">
            An NVD key is set (ends in {{ status.nvd_key_last4 }}): 50 requests in 30 seconds.
          </template>
          <template v-else>No NVD key is set: NVD allows 5 requests in 30 seconds.</template>
        </p>
        <CveSources :status="status" />
        <section aria-labelledby="cve-lookup" class="mb-6">
          <h2 id="cve-lookup" class="text-subtitle-1 font-weight-medium mb-2">Look up a CVE</h2>
          <CveLookup />
        </section>
        <section aria-labelledby="cve-match">
          <h2 id="cve-match" class="text-subtitle-1 font-weight-medium mb-2">
            Find the CVEs of a product and version
          </h2>
          <CveMatchForm />
        </section>
        <NvdKeyDialog v-model="keying" :save="saveKey" />
      </template>
    </StateView>
  </v-container>
</template>
