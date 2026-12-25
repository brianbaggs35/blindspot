<script setup lang="ts">
import { mdiCogOutline, mdiDownload, mdiPlayCircleOutline, mdiRestore } from "@mdi/js";
import type { ToolImage, ToolSetting } from "../../api/types";
import {
  RISK_COLORS,
  RISKS,
  STATUS_COLORS,
  STATUS_LABELS,
  WHERE_LABELS,
  customised,
  imageName,
  whereOf,
} from "../../tools";
import InstallHelp from "./InstallHelp.vue";

defineProps<{ tool: ToolSetting; isAdmin: boolean; image?: ToolImage | undefined }>();
defineEmits<{ edit: []; test: []; reset: []; download: [] }>();
</script>

<template>
  <v-card border class="mb-3" :aria-label="tool.name">
    <v-card-item>
      <v-card-title class="d-flex align-center flex-wrap ga-2">
        <span>{{ tool.name }}</span>
        <code class="text-caption">{{ tool.id }}</code>
        <v-chip size="small" label :color="RISK_COLORS[tool.risk]" variant="tonal">
          {{ RISKS.find((one) => one.value === tool.risk)?.title }}
        </v-chip>
        <v-chip size="small" label variant="outlined">{{ tool.origin }}</v-chip>
        <v-chip size="small" label :color="STATUS_COLORS[tool.effective.status]" variant="tonal">
          {{ STATUS_LABELS[tool.effective.status] }}
        </v-chip>
      </v-card-title>
      <v-card-subtitle class="text-wrap">{{ tool.explain }}</v-card-subtitle>
    </v-card-item>
    <v-card-text>
      <dl class="bs-facts">
        <dt>Runs</dt>
        <dd>{{ whereOf(tool.effective) }}</dd>
        <template v-if="tool.effective.problem">
          <dt>Problem</dt>
          <dd>{{ tool.effective.problem }}</dd>
        </template>
        <template v-if="tool.effective.offer">
          <dt>Another way</dt>
          <dd>
            It would run {{ WHERE_LABELS[tool.effective.offer] }}. Choose that in its settings if
            you want it.
          </dd>
        </template>
        <template v-if="tool.effective.path">
          <dt>Program</dt>
          <dd>{{ tool.effective.path }}</dd>
        </template>
        <template v-if="tool.image">
          <dt>Image</dt>
          <dd class="bs-address">{{ imageName(tool.image) }}</dd>
        </template>
        <template v-if="image">
          <dt>Download</dt>
          <dd data-test="download">
            <template v-if="image.present">The image is on this machine.</template>
            <template v-else-if="image.running">
              <v-progress-linear
                :model-value="image.percent"
                :aria-label="`Downloading the image of ${tool.name}`"
                color="primary"
                height="8"
                rounded
              />
              <span>Downloading, {{ image.percent }}%</span>
            </template>
            <template v-else>
              Not downloaded yet<template v-if="image.size_mb"> ({{ image.size_mb }} MB)</template>.
              <span v-if="image.problem" class="text-error">{{ image.problem }}</span>
            </template>
          </dd>
        </template>
        <template v-if="tool.license">
          <dt>Licence</dt>
          <dd data-test="licence">
            {{ tool.license }}
            <template v-if="tool.licensing_note"> · {{ tool.licensing_note }}</template>
          </dd>
        </template>
        <dt>Limits</dt>
        <dd>
          {{ tool.limits.timeout_s }} s, {{ tool.limits.max_output_mb }} MB of output,
          {{
            tool.limits.rate_per_s
              ? `${tool.limits.rate_per_s} requests per second`
              : "no rate limit"
          }}, up to {{ tool.limits.max_risk }}
        </dd>
      </dl>
      <InstallHelp v-if="tool.install.length" :steps="tool.install" :tool="tool.name" />
    </v-card-text>
    <v-card-actions v-if="isAdmin">
      <v-btn :prepend-icon="mdiCogOutline" @click="$emit('edit')">Settings</v-btn>
      <v-btn
        v-if="tool.effective.mode === 'local'"
        :prepend-icon="mdiPlayCircleOutline"
        @click="$emit('test')"
      >
        Test
      </v-btn>
      <v-btn
        v-if="image && !image.present && !image.running"
        :prepend-icon="mdiDownload"
        @click="$emit('download')"
      >
        Download image
      </v-btn>
      <v-btn v-if="customised(tool)" :prepend-icon="mdiRestore" @click="$emit('reset')">
        Reset
      </v-btn>
    </v-card-actions>
  </v-card>
</template>

<style scoped>
.bs-facts {
  display: grid;
  gap: 0.25rem 1rem;
  grid-template-columns: max-content 1fr;
}
.bs-facts dt {
  font-weight: 500;
}
.bs-facts dd {
  overflow-wrap: anywhere;
}
.bs-address {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 0.8rem;
}
</style>
