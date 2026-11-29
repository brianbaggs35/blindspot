<script setup lang="ts">
import { mdiMagnify } from "@mdi/js";
import { computed, ref } from "vue";
import { api, describe } from "../../api/client";
import type { Cve } from "../../api/types";
import { CVE_PATTERN } from "../../cve";
import CveCard from "./CveCard.vue";

// Look up one CVE by its id.
const id = ref("");
const found = ref<Cve | null>(null);
const busy = ref(false);
const failure = ref("");
const clean = computed(() => id.value.trim().toUpperCase());
const valid = computed(() => CVE_PATTERN.test(clean.value));

async function look() {
  busy.value = true;
  failure.value = "";
  try {
    found.value = await api<Cve>("GET", `/api/cve/${clean.value}`);
  } catch (error) {
    found.value = null;
    failure.value = describe(error);
  } finally {
    busy.value = false;
  }
}
</script>

<template>
  <v-form class="bs-match" @submit.prevent="look">
    <v-text-field
      v-model="id"
      label="CVE id"
      density="comfortable"
      hint="For example CVE-2021-44228"
      persistent-hint
      :error-messages="id !== '' && !valid ? 'This is not a CVE id' : []"
    />
    <v-btn
      type="submit"
      color="primary"
      variant="flat"
      :prepend-icon="mdiMagnify"
      :loading="busy"
      :disabled="!valid"
    >
      Look up
    </v-btn>
  </v-form>
  <v-alert v-if="failure" type="error" variant="tonal" class="mt-4" role="alert">
    {{ failure }}
  </v-alert>
  <CveCard v-if="found" :cve="found" class="mt-4" />
</template>
