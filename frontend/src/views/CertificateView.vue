<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import { describe } from "../api/client";
import { getCertificate, renewCertificate, type CertificateOverview } from "../certificate";
import PageHeader from "../components/PageHeader.vue";
import StateView from "../components/StateView.vue";
import { askIssue, secureAddress, startIssue, type CertificateJob } from "../setup";
import { useJobFollower } from "../setup-follow";
import { useAuthStore } from "../stores/auth";
import AutoRenewal from "./certificate/AutoRenewal.vue";
import CurrentCertificate from "./certificate/CurrentCertificate.vue";
import NewCertificate from "./certificate/NewCertificate.vue";
import JobProgress from "./setup/JobProgress.vue";

// The HTTPS certificate: what is installed, getting a new one, and renewing. One certificate job
// runs at a time, so the page follows one.
const auth = useAuthStore();
const overview = ref<CertificateOverview | null>(null);
const state = ref<"loading" | "error" | "ready">("loading");
const failure = ref("");
const starting = ref(false);
const startFailure = ref("");
const { job, failure: followFailure, follow } = useJobFollower();

const busy = computed(() => starting.value || job.value?.status === "running");
const progressLabel = computed(() =>
  job.value?.kind === "renew" ? "Renewing the certificate" : "Issuing the certificate",
);
const address = computed(() =>
  overview.value && job.value?.status === "succeeded"
    ? secureAddress(job.value.host, overview.value.https_port)
    : "",
);

// The first load shows the skeleton; later ones (after a job, or a change of the renewal settings)
// refresh in place.
let latest = 0;
async function load(): Promise<void> {
  const mine = ++latest;
  try {
    const next = await getCertificate();
    if (mine !== latest) return;
    // A job that is still running, or that failed (a renewal of its own, say), is worth showing.
    if (state.value !== "ready" && next.job && next.job.status !== "succeeded") {
      follow(next.job, askIssue);
    }
    overview.value = next;
    state.value = "ready";
    failure.value = "";
  } catch (error) {
    if (mine !== latest) return;
    failure.value = describe(error);
    if (state.value !== "ready") state.value = "error";
  }
}

function retry(): void {
  state.value = "loading";
  void load();
}

async function start(begin: () => Promise<CertificateJob>): Promise<void> {
  startFailure.value = "";
  starting.value = true;
  try {
    follow(await begin(), askIssue);
  } catch (error) {
    startFailure.value = describe(error);
  } finally {
    starting.value = false;
  }
}

// A finished job changes what is installed.
watch(
  () => job.value?.status,
  (status) => {
    if (status === "succeeded") void load();
  },
);

onMounted(() => void load());
</script>

<template>
  <v-container fluid>
    <PageHeader
      title="HTTPS certificate"
      subtitle="Get a certificate browsers trust from Let's Encrypt, and keep it renewed."
    />
    <StateView
      :state="state"
      title="The certificate could not be loaded"
      :message="failure"
      action-label="Try again"
      @action="retry"
    >
      <div v-if="overview" class="bs-certificate">
        <v-alert v-if="failure" type="warning" variant="tonal" class="mb-4" role="alert">
          The last check failed, so this may be out of date: {{ failure }}
        </v-alert>
        <CurrentCertificate :overview="overview" :busy="busy" @renew="start(renewCertificate)" />
        <v-alert v-if="startFailure" type="error" variant="tonal" class="mb-4" role="alert">
          {{ startFailure }}
        </v-alert>
        <JobProgress v-if="job" :job="job" :label="progressLabel" class="mb-4" />
        <v-alert v-if="followFailure" type="error" variant="tonal" class="mb-4" role="alert">
          {{ followFailure }}
        </v-alert>
        <v-alert v-if="address" type="success" variant="tonal" class="mb-4">
          <template v-if="overview.own_certificate">
            The certificate is saved. Your own certificate is still the one being served.
          </template>
          <template v-else>
            The certificate is in place. Reload the page at <a :href="address">{{ address }}</a> to
            use it.
          </template>
        </v-alert>
        <NewCertificate
          :overview="overview"
          :email="auth.user?.email ?? ''"
          :busy="busy"
          @issue="(host, provider, email) => start(() => startIssue(host, provider, email))"
        />
        <AutoRenewal :renewal="overview.renewal" @saved="load" />
      </div>
    </StateView>
  </v-container>
</template>

<style scoped>
.bs-certificate {
  max-width: 720px;
}
</style>
