<script setup lang="ts">
import {
  mdiArrowLeft,
  mdiCogOutline,
  mdiDelete,
  mdiDownload,
  mdiPencil,
  mdiPlayCircleOutline,
} from "@mdi/js";
import { computed, onMounted, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { api, describe } from "../api/client";
import type { ToolDetail, ToolParam, ToolSetting, ToolSettings, ToolWhen } from "../api/types";
import ConfirmDialog from "../components/ConfirmDialog.vue";
import PageHeader from "../components/PageHeader.vue";
import StateView from "../components/StateView.vue";
import { useToolImages } from "../composables/useToolImages";
import { useToolTest } from "../composables/useToolTest";
import { useAuthStore } from "../stores/auth";
import {
  CATEGORIES,
  RISK_COLORS,
  RISKS,
  STATUS_COLORS,
  STATUS_LABELS,
  WHERE_LABELS,
  whereOf,
} from "../tools";
import InstallHelp from "./tools/InstallHelp.vue";
import PreviewCard from "./tools/custom/PreviewCard.vue";
import ToolSettingsDialog from "./tools/ToolSettingsDialog.vue";
import ToolTestDialog from "./tools/ToolTestDialog.vue";

const route = useRoute();
const router = useRouter();
const auth = useAuthStore();

const id = computed(() => String(route.params["id"]));
const detail = ref<ToolDetail | null>(null);
const setting = ref<ToolSetting | null>(null);
const state = ref<"loading" | "error" | "ready">("loading");
const failure = ref("");
const notice = ref("");
const noticeOpen = ref(false);

function tell(message: string) {
  notice.value = message;
  noticeOpen.value = true;
}

async function load(quiet = false) {
  if (!quiet) state.value = "loading";
  try {
    const [found, settings] = await Promise.all([
      api<ToolDetail>("GET", `/api/tools/${id.value}`),
      api<ToolSettings>("GET", "/api/tools/settings"),
    ]);
    if (found.origin !== "custom") {
      failure.value = "That tool comes with Blindspot; see it on the Tools page.";
      state.value = "error";
      return;
    }
    detail.value = found;
    setting.value = settings.tools.find((one) => one.id === found.id) ?? null;
    state.value = "ready";
    void loadImages(settings.docker.reachable);
  } catch (error) {
    failure.value = describe(error);
    state.value = "error";
  }
}

const { images, loadImages } = useToolImages(() => load(true));
const image = computed(() => images.value.find((one) => one.tool_id === id.value));
const { testName, testOpen, testing, testResult, testFailure, test } = useToolTest();

async function download() {
  try {
    await api("POST", `/api/tools/settings/${id.value}/image`);
    await loadImages(true);
  } catch (error) {
    tell(`Could not download it: ${describe(error)}`);
  }
}

const editOpen = ref(false);
const removeOpen = ref(false);
const remove = () => api("DELETE", `/api/tools/custom/${id.value}`);

async function saved() {
  await load(true);
  tell("The settings were saved.");
}

const manifest = computed(() => detail.value?.manifest);
const categoryTitle = computed(
  () => CATEGORIES.find((one) => one.value === manifest.value?.category)?.title,
);
const riskTitle = computed(() => RISKS.find((one) => one.value === detail.value?.risk)?.title);

const paramText = (param: ToolParam) =>
  [
    param.type,
    ...(param.required ? ["required"] : []),
    ...(param.many ? ["a list"] : []),
    ...(param.default === null ? [] : [`default ${String(param.default)}`]),
    ...(param.values ? [`one of ${param.values.join(", ")}`] : []),
  ].join(", ") + (param.description ? `: ${param.description}` : "");

const argText = (item: string | ToolWhen) => {
  if (typeof item === "string") return item;
  const equals = item.equals === null ? "is set" : `is ${String(item.equals)}`;
  return `${item.args.join(" ")}  (only when ${item.when} ${equals})`;
};

onMounted(() => load());
watch(id, () => load());
</script>

<template>
  <v-container>
    <v-btn variant="text" :prepend-icon="mdiArrowLeft" to="/tools/custom" class="mb-2">
      Custom tools
    </v-btn>
    <StateView
      :state="state"
      title="Could not load the tool"
      :message="failure"
      action-label="Try again"
      @action="load()"
    >
      <template v-if="detail && manifest && setting">
        <PageHeader :title="detail.name" :subtitle="detail.explain">
          <template v-if="auth.isAdmin" #actions>
            <v-btn
              color="primary"
              :prepend-icon="mdiPencil"
              :to="`/tools/custom/${detail.id}/edit`"
            >
              Edit
            </v-btn>
            <v-btn :prepend-icon="mdiCogOutline" @click="editOpen = true">Settings</v-btn>
            <v-btn
              v-if="setting.effective.mode === 'local' && manifest.version"
              :prepend-icon="mdiPlayCircleOutline"
              @click="test(detail)"
            >
              Test
            </v-btn>
            <v-btn color="error" :prepend-icon="mdiDelete" @click="removeOpen = true">
              Delete
            </v-btn>
          </template>
        </PageHeader>

        <div class="d-flex flex-wrap ga-2 mb-4">
          <code class="text-caption align-self-center">{{ detail.id }}</code>
          <v-chip size="small" label variant="outlined">{{ categoryTitle }}</v-chip>
          <v-chip size="small" label :color="RISK_COLORS[detail.risk]" variant="tonal">
            {{ riskTitle }}
          </v-chip>
          <v-chip
            size="small"
            label
            :color="STATUS_COLORS[setting.effective.status]"
            variant="tonal"
          >
            {{ STATUS_LABELS[setting.effective.status] }}
          </v-chip>
        </div>

        <v-card border class="mb-4" aria-label="How it runs">
          <v-card-item title="How it runs" />
          <v-card-text>
            <dl class="bs-facts">
              <dt>Runs</dt>
              <dd>{{ whereOf(setting.effective) }}</dd>
              <template v-if="setting.effective.problem">
                <dt>Problem</dt>
                <dd>{{ setting.effective.problem }}</dd>
              </template>
              <template v-if="setting.effective.offer">
                <dt>Another way</dt>
                <dd>
                  It would run {{ WHERE_LABELS[setting.effective.offer] }}. Choose that in its
                  settings if you want it.
                </dd>
              </template>
              <dt>{{ manifest.image ? "Program in the image" : "Program" }}</dt>
              <dd>
                <code>{{ manifest.binary }}</code>
              </dd>
              <template v-if="manifest.image">
                <dt>Image</dt>
                <dd class="bs-address">
                  <code>{{ manifest.image }}</code>
                </dd>
              </template>
              <template v-if="image">
                <dt>Download</dt>
                <dd data-test="download">
                  <template v-if="image.present">The image is on this machine.</template>
                  <template v-else-if="image.running">
                    <v-progress-linear
                      :model-value="image.percent"
                      :aria-label="`Downloading the image of ${detail.name}`"
                      color="primary"
                      height="8"
                      rounded
                    />
                    <span>Downloading, {{ image.percent }}%</span>
                  </template>
                  <template v-else>
                    Not downloaded yet.
                    <span v-if="image.problem" class="text-error">{{ image.problem }}</span>
                    <v-btn
                      v-if="auth.isAdmin"
                      size="small"
                      :prepend-icon="mdiDownload"
                      class="ms-2"
                      @click="download"
                    >
                      Download image
                    </v-btn>
                  </template>
                </dd>
              </template>
              <dt>Could go wrong</dt>
              <dd>{{ manifest.could_go_wrong }}</dd>
              <dt>Limits</dt>
              <dd>
                {{ manifest.timeout_s }} s, {{ manifest.max_output_mb }} MB of output, ends well
                with exit code {{ manifest.ok_exit_codes.join(" or ") }}
              </dd>
              <dt>Findings</dt>
              <dd>
                {{
                  manifest.parsers.length
                    ? `Read by ${manifest.parsers.join(", ")}`
                    : "The raw output is kept; nothing is read from it."
                }}
              </dd>
              <template v-if="manifest.homepage">
                <dt>Homepage</dt>
                <dd class="bs-address">
                  <a :href="manifest.homepage" target="_blank" rel="noopener noreferrer">
                    {{ manifest.homepage }}
                  </a>
                </dd>
              </template>
            </dl>
            <InstallHelp
              v-if="setting.install.length"
              :steps="setting.install"
              :tool="detail.name"
            />
          </v-card-text>
        </v-card>

        <v-card border class="mb-4" aria-label="Command">
          <v-card-item title="Command" />
          <v-card-text>
            <pre class="bs-command" data-test="arguments">{{
              [manifest.binary, ...manifest.argv.map(argText)].join("\n")
            }}</pre>
            <h3 class="text-subtitle-1 mt-3 mb-1">Values it takes</h3>
            <p v-if="!Object.keys(manifest.params).length">None.</p>
            <dl v-else class="bs-facts">
              <template v-for="(param, name) in manifest.params" :key="name">
                <dt>{{ name }}</dt>
                <dd>
                  {{ paramText(param) }}
                </dd>
              </template>
            </dl>
          </v-card-text>
        </v-card>

        <PreviewCard v-if="auth.isAdmin" :key="detail.fingerprint" :manifest="manifest" />

        <v-alert type="info" variant="tonal" class="mb-4">
          Agents use a tool only when a test names it. Add this one to a test's playbook in
          <router-link to="/methodologies">Methodologies</router-link>.
        </v-alert>

        <ToolSettingsDialog v-model="editOpen" :tool="setting" @saved="saved" />
        <ToolTestDialog
          v-model="testOpen"
          :name="testName"
          :result="testResult"
          :failure="testFailure"
          :busy="testing"
        />
        <ConfirmDialog
          v-model="removeOpen"
          title="Delete this tool?"
          :message="`${detail.name} is removed, with its settings. Tests that name it can no longer run it.`"
          confirm-label="Delete"
          :action="remove"
          danger
          @done="router.push('/tools/custom')"
        />
      </template>
    </StateView>
    <v-snackbar v-model="noticeOpen" timeout="5000">{{ notice }}</v-snackbar>
  </v-container>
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
  overflow-wrap: anywhere;
}
.bs-command {
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
</style>
