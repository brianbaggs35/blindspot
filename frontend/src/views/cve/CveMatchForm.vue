<script setup lang="ts">
import { mdiMagnify, mdiPlus } from "@mdi/js";
import { ref } from "vue";
import { api, describe } from "../../api/client";
import type { Cve, CveMatch } from "../../api/types";
import CveCard from "./CveCard.vue";

// Find the CVEs of a product and a version (a CPE name, and a package of an ecosystem such as Maven
// or PyPI), the most worrying first. Where it is used to fill a finding, each result has a button
// to add it.
const props = defineProps<{ addable?: boolean; chosen?: string[] }>();
const emit = defineEmits<{ add: [id: string] }>();

const onFinding = (id: string) => props.chosen?.includes(id) === true;

const product = ref("");
const version = ref("");
const vendor = ref("");
const ecosystem = ref("");
const found = ref<Cve[] | null>(null);
const busy = ref(false);
const failure = ref("");

async function search() {
  busy.value = true;
  failure.value = "";
  const body: CveMatch = { product: product.value.trim(), version: version.value.trim() };
  if (vendor.value.trim() !== "") body.vendor = vendor.value.trim();
  if (ecosystem.value.trim() !== "") body.ecosystem = ecosystem.value.trim();
  try {
    found.value = (await api<{ cves: Cve[] }>("POST", "/api/cve/match", body)).cves;
  } catch (error) {
    found.value = null;
    failure.value = describe(error);
  } finally {
    busy.value = false;
  }
}
</script>

<template>
  <v-form class="bs-match" @submit.prevent="search">
    <v-text-field v-model="product" label="Product or package" required density="comfortable" />
    <v-text-field v-model="version" label="Version" required density="comfortable" />
    <v-text-field
      v-model="vendor"
      label="Vendor (optional)"
      density="comfortable"
      hint="For example apache"
      persistent-hint
    />
    <v-text-field
      v-model="ecosystem"
      label="Package ecosystem (optional)"
      density="comfortable"
      hint="For example Maven, npm or PyPI"
      persistent-hint
    />
    <v-btn
      type="submit"
      color="primary"
      variant="flat"
      :prepend-icon="mdiMagnify"
      :loading="busy"
      :disabled="product.trim() === '' || version.trim() === ''"
    >
      Find CVEs
    </v-btn>
  </v-form>

  <v-alert v-if="failure" type="error" variant="tonal" class="mt-4" role="alert">
    {{ failure }}
  </v-alert>
  <section v-if="found" class="mt-4" aria-label="Matching CVEs">
    <p v-if="found.length === 0" class="text-body-2" data-test="no-matches">
      No CVE was found for this product and version.
    </p>
    <output v-else class="d-block text-body-2 mb-3" aria-label="Number of matching CVEs">
      {{ found.length }} {{ found.length === 1 ? "CVE" : "CVEs" }}, the most worrying first.
    </output>
    <CveCard v-for="one in found" :key="one.id" :cve="one">
      <template v-if="props.addable" #actions>
        <v-btn
          variant="tonal"
          size="small"
          :prepend-icon="mdiPlus"
          :disabled="onFinding(one.id)"
          @click="emit('add', one.id)"
        >
          {{ onFinding(one.id) ? "On this finding" : "Add to this finding" }}
        </v-btn>
      </template>
    </CveCard>
  </section>
</template>
