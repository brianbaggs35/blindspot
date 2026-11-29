<script setup lang="ts">
import { mdiMagnify, mdiPencilOutline } from "@mdi/js";
import { computed, onMounted, ref, watch } from "vue";
import { api, describe } from "../../api/client";
import type { Cve } from "../../api/types";
import CveCard from "../cve/CveCard.vue";
import CveIdsDialog from "../cve/CveIdsDialog.vue";
import CveMatchForm from "../cve/CveMatchForm.vue";

// The known vulnerabilities of a finding: each CVE with its CVSS score, whether it is exploited
// in the wild and how likely it is to be. What cannot be refreshed is shown from the cache and
// says so. An administrator can type the ids, or find them by product and version.
const props = defineProps<{ pentestId: string; findingId: string; canEdit: boolean }>();
const emit = defineEmits<{ changed: [message: string] }>();

const cves = ref<Cve[]>([]);
const state = ref<"loading" | "error" | "ready">("loading");
const failure = ref("");
const typing = ref(false);
const searching = ref(false);

const path = computed(() => `/api/pentests/${props.pentestId}/findings/${props.findingId}/cves`);
const ids = computed(() => cves.value.map((one) => one.id));
let latest = 0;

async function load() {
  const mine = ++latest;
  try {
    const list = await api<{ cves: Cve[] }>("GET", path.value);
    if (mine !== latest) return;
    cves.value = list.cves;
    failure.value = "";
    state.value = "ready";
  } catch (error) {
    if (mine !== latest) return;
    failure.value = describe(error);
    state.value = "error";
  }
}

/** Replace the finding's CVEs; throws the words to show. */
async function save(next: string[]): Promise<void> {
  const list = await api<{ cves: Cve[] }>("PUT", path.value, { ids: next });
  latest += 1;
  cves.value = list.cves;
  state.value = "ready";
  failure.value = "";
  emit("changed", "The CVEs were saved.");
}

async function add(id: string) {
  try {
    await save([...ids.value, id]);
  } catch (error) {
    failure.value = describe(error);
  }
}

watch(() => props.findingId, load);
onMounted(load);
</script>

<template>
  <section aria-labelledby="finding-cves" class="mt-6">
    <div class="d-flex flex-wrap align-center ga-2 mb-2">
      <h2 id="finding-cves" class="text-h6">Known vulnerabilities</h2>
      <v-spacer />
      <template v-if="canEdit">
        <v-btn variant="tonal" :prepend-icon="mdiMagnify" @click="searching = true">
          Find by product and version
        </v-btn>
        <v-btn variant="tonal" :prepend-icon="mdiPencilOutline" @click="typing = true">
          Set the CVEs
        </v-btn>
      </template>
    </div>

    <v-progress-linear v-if="state === 'loading'" indeterminate aria-label="Loading the CVEs" />
    <v-alert v-if="failure" type="error" variant="tonal" class="mb-3" role="alert">
      {{ failure }}
    </v-alert>
    <p
      v-else-if="state === 'ready' && cves.length === 0"
      class="text-body-2 text-medium-emphasis"
      data-test="no-cves"
    >
      No CVE is linked to this finding.
      <template v-if="canEdit">Add the ones that apply to see how serious each is.</template>
    </p>
    <CveCard v-for="one in cves" :key="one.id" :cve="one" />

    <CveIdsDialog v-model="typing" :ids="ids" :save="save" />
    <v-dialog v-model="searching" max-width="720" aria-label="Find CVEs by product and version">
      <v-card title="Find CVEs by product and version">
        <v-card-text>
          <CveMatchForm addable :chosen="ids" @add="add" />
        </v-card-text>
        <v-card-actions>
          <v-spacer />
          <v-btn @click="searching = false">Done</v-btn>
        </v-card-actions>
      </v-card>
    </v-dialog>
  </section>
</template>
