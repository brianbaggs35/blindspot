<script setup lang="ts">
import { mdiAlertCircle, mdiCheckCircle, mdiCircleOutline, mdiProgressClock } from "@mdi/js";
import { computed } from "vue";
import type { CertificateJob, StepState } from "../../setup";

// How a certificate job is going: a bar, each step with what state it is in (in words as well as an
// icon), what went wrong, and what the tool printed (keys are already scrubbed on the server).
const props = defineProps<{ job: CertificateJob; label: string }>();

const ICONS: Record<StepState, string> = {
  waiting: mdiCircleOutline,
  running: mdiProgressClock,
  done: mdiCheckCircle,
  failed: mdiAlertCircle,
};
const WORDS: Record<StepState, string> = {
  waiting: "not yet",
  running: "in progress",
  done: "done",
  failed: "failed",
};

const ENDED = { succeeded: "Finished", failed: "Stopped" } as const;

const current = computed(() => {
  const running = props.job.steps.find((step) => step.state === "running");
  if (running) return running.label;
  const { status } = props.job;
  return status === "running" ? "" : ENDED[status];
});
</script>

<template>
  <section class="mt-4" :aria-label="label">
    <v-progress-linear
      :model-value="job.percent"
      :color="
        job.status === 'failed' ? 'error' : job.status === 'succeeded' ? 'success' : 'primary'
      "
      height="8"
      rounded
      :aria-label="`${label}: ${String(job.percent)} percent`"
    />
    <output class="d-block text-body-2 mt-2" aria-live="polite" :aria-label="`${label}, now`">{{
      current
    }}</output>
    <ol class="bs-steps text-body-2 mt-2">
      <li v-for="step in job.steps" :key="step.id" :class="`bs-step-${step.state}`">
        <v-icon :icon="ICONS[step.state]" size="small" aria-hidden="true" />
        {{ step.label }}
        <span class="text-medium-emphasis">({{ WORDS[step.state] }})</span>
      </li>
    </ol>
    <v-alert v-if="job.error" type="error" variant="tonal" class="mt-3" role="alert">
      {{ job.error }}
    </v-alert>
    <details v-if="job.log.length > 0" class="mt-3">
      <summary class="text-body-2">What the certificate tool said</summary>
      <pre class="bs-log mono text-caption mt-2">{{ job.log.join("\n") }}</pre>
    </details>
  </section>
</template>
