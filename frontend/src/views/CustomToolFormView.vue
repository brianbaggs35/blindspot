<script setup lang="ts">
import { mdiArrowLeft, mdiMagnify } from "@mdi/js";
import { computed, onMounted, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { api, describe } from "../api/client";
import type { ImageFound, ToolDetail, ToolManifest } from "../api/types";
import PageHeader from "../components/PageHeader.vue";
import StateView from "../components/StateView.vue";
import { CATEGORIES, RISKS } from "../tools";
import {
  RISK_HELP,
  type ToolDraft,
  blankDraft,
  bodyOfTool,
  draftOfTool,
  idFor,
  problemOf,
} from "../toolForm";
import ArgsEditor from "./tools/custom/ArgsEditor.vue";
import ParamsEditor from "./tools/custom/ParamsEditor.vue";

const route = useRoute();
const router = useRouter();

const editing = computed(() => (route.params["id"] ? String(route.params["id"]) : null));
const draft = ref<ToolDraft>(blankDraft());
const previous = ref<ToolManifest | null>(null);
const parsers = ref<string[]>([]);
const state = ref<"loading" | "error" | "ready">("loading");
const failure = ref("");
const problem = ref("");
const busy = ref(false);
const searching = ref(false);
// The name the pinned image was found for, and what was said about it.
const foundFor = ref("");
const found = ref<ImageFound | null>(null);
const idTouched = ref(false);

async function load() {
  state.value = "loading";
  previous.value = null;
  draft.value = blankDraft();
  foundFor.value = "";
  found.value = null;
  idTouched.value = false;
  problem.value = "";
  try {
    const [names, tool] = await Promise.all([
      api<string[]>("GET", "/api/tools/custom/parsers"),
      editing.value === null ? null : api<ToolDetail>("GET", `/api/tools/${editing.value}`),
    ]);
    parsers.value = names;
    if (tool !== null) {
      if (tool.origin !== "custom") {
        failure.value = "Only a custom tool can be changed.";
        state.value = "error";
        return;
      }
      previous.value = tool.manifest;
      draft.value = draftOfTool(tool.manifest);
      foundFor.value = draft.value.image_name;
      idTouched.value = true;
    }
    state.value = "ready";
  } catch (error) {
    failure.value = describe(error);
    state.value = "error";
  }
}

function rename(name: string) {
  draft.value.name = name;
  if (!idTouched.value) draft.value.id = idFor(name);
}

function changeId(id: string) {
  draft.value.id = id;
  idTouched.value = true;
}

/** Pin the image named in the form; false when it could not be. */
async function findImage(): Promise<boolean> {
  searching.value = true;
  problem.value = "";
  const name = draft.value.image_name;
  try {
    const answer = await api<ImageFound>("POST", "/api/tools/custom/image", { name });
    found.value = answer;
    foundFor.value = name;
    draft.value.image = answer.image;
    return true;
  } catch (error) {
    problem.value = describe(error);
    found.value = null;
    draft.value.image = "";
    return false;
  } finally {
    searching.value = false;
  }
}

const stale = computed(() => draft.value.image === "" || draft.value.image_name !== foundFor.value);

async function save() {
  problem.value = problemOf(draft.value);
  if (problem.value) return;
  busy.value = true;
  try {
    if (draft.value.source === "docker" && stale.value && !(await findImage())) return;
    const body = bodyOfTool(draft.value, previous.value);
    const saved =
      editing.value === null
        ? await api<ToolDetail>("POST", "/api/tools/custom", body)
        : await api<ToolDetail>("PUT", `/api/tools/custom/${editing.value}`, body);
    await fetchImage(saved.id);
    await router.push(`/tools/custom/${saved.id}`);
  } catch (error) {
    problem.value = describe(error);
  } finally {
    busy.value = false;
  }
}

/** Start the download of an image Docker does not have yet, so the first run does not wait. A
 * failure is not the tool's: the page of the tool offers the download again. */
async function fetchImage(id: string) {
  if (draft.value.source !== "docker" || found.value?.present !== false) return;
  try {
    await api("POST", `/api/tools/settings/${id}/image`);
  } catch {
    // The tool is saved; its page says what is missing.
  }
}

const names = computed(() =>
  draft.value.params.map((row) => row.name.trim()).filter((name) => name !== ""),
);
const back = computed(() =>
  editing.value === null ? "/tools/custom" : `/tools/custom/${editing.value}`,
);

onMounted(load);
watch(editing, load);
</script>

<template>
  <v-container>
    <v-btn variant="text" :prepend-icon="mdiArrowLeft" :to="back" class="mb-2">Back</v-btn>
    <PageHeader
      :title="editing === null ? 'Add a tool' : 'Edit the tool'"
      subtitle="A program Blindspot does not ship with, run from a Docker image or a path you mounted"
    />
    <StateView
      :state="state"
      title="Could not load the form"
      :message="failure"
      action-label="Try again"
      @action="load"
    >
      <v-form aria-label="Tool" @submit.prevent="save">
        <v-card border class="mb-4">
          <v-card-item title="What it is" />
          <v-card-text>
            <div class="bs-grid">
              <v-text-field :model-value="draft.name" label="Name" @update:model-value="rename" />
              <v-text-field
                :model-value="draft.id"
                label="Id"
                :disabled="editing !== null"
                hint="x. followed by letters and numbers. It cannot change later."
                persistent-hint
                @update:model-value="changeId"
              />
              <v-select
                v-model="draft.category"
                :items="CATEGORIES"
                item-title="title"
                item-value="value"
                label="Category it is for"
              />
              <v-select
                v-model="draft.risk"
                :items="RISKS"
                item-title="title"
                item-value="value"
                label="Most it can do"
                :hint="RISK_HELP[draft.risk]"
                persistent-hint
              />
            </div>
            <v-textarea v-model="draft.explain" label="What it does" rows="2" class="mt-3" />
            <v-textarea v-model="draft.could_go_wrong" label="What could go wrong" rows="2" />
            <v-text-field v-model="draft.homepage" label="Homepage (optional, https://)" />
          </v-card-text>
        </v-card>

        <v-card border class="mb-4">
          <v-card-item title="Where it runs" />
          <v-card-text>
            <v-radio-group v-model="draft.source" aria-label="Where it runs" hide-details>
              <v-radio label="A Docker image" value="docker" />
              <v-radio label="A program installed in the Blindspot container" value="local" />
            </v-radio-group>
            <template v-if="draft.source === 'docker'">
              <div class="d-flex flex-wrap ga-2 align-start mt-2">
                <v-text-field
                  v-model="draft.image_name"
                  label="Image"
                  hint="Such as projectdiscovery/nuclei:latest or ghcr.io/owner/tool:1.2."
                  persistent-hint
                  class="bs-image"
                />
                <v-btn :prepend-icon="mdiMagnify" :loading="searching" @click="findImage">
                  Find image
                </v-btn>
              </div>
              <v-alert
                v-if="draft.image && !stale"
                type="success"
                variant="tonal"
                density="compact"
                class="mt-2"
                data-test="pinned"
              >
                <span class="bs-address">Pinned to {{ draft.image }}.</span>
                <template v-if="found && !found.present">
                  Blindspot downloads it when you save.
                </template>
              </v-alert>
              <v-alert type="warning" variant="tonal" density="compact" class="mt-2">
                Blindspot did not build or check this image. Saving it lets Blindspot download and
                run it, so only name one you trust.
              </v-alert>
              <v-text-field
                v-model="draft.program"
                label="Program to run inside the image"
                class="mt-3"
              />
            </template>
            <v-text-field
              v-else
              v-model="draft.program"
              label="Path of the program"
              hint="Inside the Blindspot container, such as /opt/custom-tools/mytool. Mount its folder in compose.yaml."
              persistent-hint
              class="mt-3"
            />
          </v-card-text>
        </v-card>

        <v-card border class="mb-4">
          <v-card-item
            title="Values it takes"
            subtitle="Each value is checked, and fills exactly one argument. No shell is used."
          />
          <v-card-text>
            <ParamsEditor v-model="draft.params" />
          </v-card-text>
        </v-card>

        <v-card border class="mb-4">
          <v-card-item
            title="Command"
            subtitle="The arguments, in order. Write {name} for a value and {name...} for a list."
          />
          <v-card-text>
            <ArgsEditor v-model="draft.args" :names="names" />
          </v-card-text>
        </v-card>

        <v-card border class="mb-4">
          <v-card-item title="Checks and limits" />
          <v-card-text>
            <v-switch
              v-model="draft.version"
              label="Check the version of the program (used by Test)"
              color="primary"
              hide-details
            />
            <div v-if="draft.version" class="bs-grid mt-2">
              <v-textarea v-model="draft.version_args" label="Arguments, one to a line" rows="2" />
              <v-text-field v-model="draft.version_pattern" label="Pattern with one group" />
            </div>
            <div class="bs-grid mt-3">
              <v-text-field v-model="draft.timeout_s" type="number" label="Timeout (seconds)" />
              <v-text-field v-model="draft.max_output_mb" type="number" label="Output cap (MB)" />
              <v-text-field
                v-model="draft.memory_mb"
                type="number"
                label="Memory in MB (optional)"
              />
              <v-text-field v-model="draft.ok_exit_codes" label="Exit codes that mean it worked" />
              <v-select
                v-model="draft.parsers"
                :items="parsers"
                label="Read its output as (optional)"
                multiple
                chips
                hint="Findings are read from output in this shape."
                persistent-hint
              />
            </div>
          </v-card-text>
        </v-card>

        <v-alert v-if="problem" type="error" variant="tonal" class="mb-4" role="alert">
          {{ problem }}
        </v-alert>
        <div class="d-flex ga-2">
          <v-btn type="submit" color="primary" variant="flat" :loading="busy">Save</v-btn>
          <v-btn :to="back" :disabled="busy">Cancel</v-btn>
        </div>
      </v-form>
    </StateView>
  </v-container>
</template>

<style scoped>
.bs-grid {
  display: grid;
  gap: 0.75rem;
  grid-template-columns: repeat(auto-fit, minmax(min(15rem, 100%), 1fr));
}
.bs-image {
  flex: 1 1 18rem;
}
.bs-address {
  overflow-wrap: anywhere;
}
</style>
