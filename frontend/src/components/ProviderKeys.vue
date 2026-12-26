<script setup lang="ts">
import { computed } from "vue";
import { missingVariables, type SetupProvider } from "../setup";

// Where a DNS provider's keys come from and whether the container has them. The keys are never
// typed or shown here: they are in the container's environment (the .env file). The slot adds what
// else a restart changes for the page that uses this.
const props = defineProps<{ provider: SetupProvider }>();

const missing = computed(() => missingVariables(props.provider));
</script>

<template>
  <div>
    <p class="text-body-2">
      Make a key at: {{ provider.where }}. Put it in the <code>.env</code> file next to
      <code>compose.yaml</code> under these names, then restart Blindspot with
      <code>docker compose up -d</code>:
    </p>
    <ul class="bs-rules text-body-2 mb-2" aria-label="Keys in the environment">
      <li v-for="variable in provider.variables" :key="variable.name">
        <code>{{ variable.name }}</code> ({{ variable.label }}):
        <strong :class="variable.set ? 'text-success' : variable.required ? 'text-error' : ''">
          {{ variable.set ? "found" : variable.required ? "not set" : "not set (optional)" }}
        </strong>
      </li>
    </ul>
    <v-alert v-if="missing.length > 0" type="warning" variant="tonal" class="mb-3">
      Still missing: {{ missing.join(", ") }}. After you restart, reload this page. <slot />
    </v-alert>
  </div>
</template>
