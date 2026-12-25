<script setup lang="ts">
import { mdiCheck, mdiContentCopy } from "@mdi/js";
import { ref } from "vue";
import type { ToolInstallStep } from "../../api/types";

defineProps<{ steps: ToolInstallStep[]; tool: string }>();

const copied = ref("");
const failed = ref(false);

async function copy(text: string) {
  try {
    await navigator.clipboard.writeText(text);
    copied.value = text;
    failed.value = false;
  } catch {
    copied.value = "";
    failed.value = true;
  }
}
</script>

<template>
  <v-alert
    type="info"
    variant="tonal"
    density="comfortable"
    class="mt-3"
    :title="`How to get ${tool} working`"
    data-test="install-help"
  >
    <ol class="bs-steps">
      <li v-for="step in steps" :key="step.title">
        <strong>{{ step.title }}</strong>
        <p class="mb-1">
          {{ step.detail }}
          <a v-if="step.link" :href="step.link" target="_blank" rel="noopener noreferrer">
            Read the instructions<span class="sr-only">
              for {{ step.title }} (opens a new tab)</span
            >
          </a>
        </p>
        <div v-for="command in step.commands" :key="command.label" class="bs-command">
          <span class="text-caption">{{ command.label }}</span>
          <code>{{ command.text }}</code>
          <v-btn
            size="small"
            variant="text"
            :prepend-icon="copied === command.text ? mdiCheck : mdiContentCopy"
            :aria-label="`Copy the command for ${command.label}`"
            @click="copy(command.text)"
          >
            {{ copied === command.text ? "Copied" : "Copy" }}
          </v-btn>
        </div>
      </li>
    </ol>
    <output v-if="failed" class="d-block mt-2" aria-label="Copy result">
      Your browser would not copy it. Select the command and copy it by hand.
    </output>
  </v-alert>
</template>

<style scoped>
.bs-steps {
  padding-inline-start: 1.25rem;
}
.bs-steps li + li {
  margin-top: 0.75rem;
}
.bs-command {
  align-items: center;
  display: flex;
  flex-wrap: wrap;
  gap: 0.25rem 0.75rem;
}
.bs-command code {
  font-size: 0.8rem;
  overflow-wrap: anywhere;
  white-space: pre-wrap;
}
</style>
