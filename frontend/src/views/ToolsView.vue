<script setup lang="ts">
import { mdiRefresh } from "@mdi/js";
import { computed, onMounted, onUnmounted, ref } from "vue";
import { api, describe } from "../api/client";
import type { RunMode, ToolImage, ToolSetting, ToolSettings, ToolTestResult } from "../api/types";
import PageHeader from "../components/PageHeader.vue";
import StateView from "../components/StateView.vue";
import { RUN_MODES, byCategory } from "../tools";
import { useAuthStore } from "../stores/auth";
import InstallHelp from "./tools/InstallHelp.vue";
import ToolCard from "./tools/ToolCard.vue";
import ToolSettingsDialog from "./tools/ToolSettingsDialog.vue";
import ToolTestDialog from "./tools/ToolTestDialog.vue";

const auth = useAuthStore();

const settings = ref<ToolSettings | null>(null);
const state = ref<"loading" | "error" | "ready">("loading");
const failure = ref("");
const notice = ref("");
const noticeOpen = ref(false);

function tell(message: string) {
  notice.value = message;
  noticeOpen.value = true;
}

let latest = 0;
async function load(quiet = false) {
  const mine = ++latest;
  if (!quiet) state.value = "loading";
  try {
    const found = await api<ToolSettings>("GET", "/api/tools/settings");
    if (mine !== latest) return;
    settings.value = found;
    state.value = "ready";
    void loadImages(found.docker.reachable);
  } catch (error) {
    if (mine !== latest) return;
    failure.value = describe(error);
    state.value = "error";
  }
}

// The images that can be downloaded, looked at again while one is downloading.
const WATCH_MS = 2000;
const images = ref<ToolImage[]>([]);
let watching = 0;
let timer: ReturnType<typeof setTimeout> | undefined;
let gone = false;

function imageOf(tool: ToolSetting): ToolImage | undefined {
  return images.value.find((one) => one.tool_id === tool.id);
}

function lookAgain(mine: number) {
  timer = setTimeout(() => void refreshImages(mine), WATCH_MS);
}

async function refreshImages(mine: number) {
  let found: ToolImage[];
  try {
    found = await api<ToolImage[]>("GET", "/api/tools/settings/images");
  } catch {
    // The page works without them; while one is downloading, ask again later.
    if (mine === watching && !gone && images.value.some((one) => one.running)) lookAgain(mine);
    return;
  }
  if (mine !== watching || gone) return;
  const finished = images.value.some(
    (before) =>
      before.running && found.some((now) => now.tool_id === before.tool_id && now.present),
  );
  images.value = found;
  if (found.some((one) => one.running)) lookAgain(mine);
  if (finished) await load(true); // where the tool runs has changed
}

async function loadImages(reachable: boolean) {
  clearTimeout(timer);
  const mine = ++watching;
  if (!reachable) {
    images.value = [];
    return;
  }
  await refreshImages(mine);
}

async function download(tool: ToolSetting) {
  try {
    await api("POST", `/api/tools/settings/${tool.id}/image`);
    await loadImages(true);
  } catch (error) {
    tell(`Could not download it: ${describe(error)}`);
  }
}

const hint = computed(() => RUN_MODES.find((one) => one.value === settings.value?.run_mode)?.hint);

async function chooseDefault(mode: RunMode) {
  try {
    await api("PUT", "/api/tools/settings/default", { mode });
    await load(true);
    tell("The default was saved.");
  } catch (error) {
    tell(`Could not save it: ${describe(error)}`);
  }
}

const editing = ref<ToolSetting | null>(null);
const editOpen = ref(false);
function edit(tool: ToolSetting) {
  editing.value = tool;
  editOpen.value = true;
}

async function saved(tool: ToolSetting) {
  await load(true);
  tell(`Saved the settings of ${tool.name}.`);
}

async function reset(tool: ToolSetting) {
  try {
    await api("DELETE", `/api/tools/settings/${tool.id}`);
    await load(true);
    tell(`${tool.name} is back to its defaults.`);
  } catch (error) {
    tell(`Could not do that: ${describe(error)}`);
  }
}

const testName = ref("");
const testOpen = ref(false);
const testing = ref(false);
const testResult = ref<ToolTestResult | null>(null);
const testFailure = ref("");

async function test(tool: ToolSetting) {
  testName.value = tool.name;
  testResult.value = null;
  testFailure.value = "";
  testing.value = true;
  testOpen.value = true;
  try {
    testResult.value = await api<ToolTestResult>("POST", `/api/tools/settings/${tool.id}/test`);
  } catch (error) {
    testFailure.value = describe(error);
  } finally {
    testing.value = false;
  }
}

onMounted(() => load());
onUnmounted(() => {
  gone = true;
  clearTimeout(timer);
});
</script>

<template>
  <v-container>
    <PageHeader
      title="Tools"
      subtitle="How each tool runs: Local from this container or in Docker, and the limits it runs under"
    />
    <StateView
      :state="state"
      title="Could not load the tools"
      :message="failure"
      action-label="Try again"
      @action="load()"
    >
      <template v-if="settings">
        <v-card v-if="!settings.docker.reachable" border class="mb-4" aria-label="Connect Docker">
          <v-card-item title="Docker is not connected">
            <v-card-subtitle class="text-wrap">
              {{ settings.docker.note }} Tools set to Docker cannot run until it is.
            </v-card-subtitle>
          </v-card-item>
          <v-card-text v-if="settings.docker.steps.length">
            <InstallHelp :steps="settings.docker.steps" tool="Docker" />
          </v-card-text>
          <v-card-actions>
            <v-btn :prepend-icon="mdiRefresh" @click="load(true)">Check again</v-btn>
          </v-card-actions>
        </v-card>

        <v-card border class="mb-4">
          <v-card-item title="Default" subtitle="For every tool that has no setting of its own" />
          <v-card-text>
            <v-select
              :model-value="settings.run_mode"
              :items="RUN_MODES"
              item-title="title"
              item-value="value"
              label="Where tools run"
              :disabled="!auth.isAdmin"
              :hint="hint"
              persistent-hint
              class="bs-default"
              @update:model-value="chooseDefault"
            />
            <p v-if="!auth.isAdmin" class="text-caption mt-2">
              Only an administrator can change these settings.
            </p>
          </v-card-text>
        </v-card>

        <section
          v-for="group in byCategory(settings.tools)"
          :key="group.value"
          :aria-label="group.title"
        >
          <h2 class="text-h6 mt-6 mb-3">{{ group.title }}</h2>
          <ToolCard
            v-for="tool in group.tools"
            :key="tool.id"
            :tool="tool"
            :is-admin="auth.isAdmin"
            :image="imageOf(tool)"
            @edit="edit(tool)"
            @test="test(tool)"
            @reset="reset(tool)"
            @download="download(tool)"
          />
        </section>

        <ToolSettingsDialog v-if="editing" v-model="editOpen" :tool="editing" @saved="saved" />
        <ToolTestDialog
          v-model="testOpen"
          :name="testName"
          :result="testResult"
          :failure="testFailure"
          :busy="testing"
        />
      </template>
    </StateView>
    <v-snackbar v-model="noticeOpen" timeout="5000">{{ notice }}</v-snackbar>
  </v-container>
</template>

<style scoped>
.bs-default {
  max-width: 24rem;
}
</style>
