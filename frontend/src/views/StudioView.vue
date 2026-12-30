<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { api, describe } from "../api/client";
import type {
  AgentNode,
  AgentsOverview,
  PentestSummary,
  StudioAgent,
  StudioConfig,
} from "../api/types";
import PageHeader from "../components/PageHeader.vue";
import StateView from "../components/StateView.vue";
import { useAuthStore } from "../stores/auth";
import { levelKey, levelTitle, levelsFor, type Level } from "../studio";
import StudioDryRun from "./studio/StudioDryRun.vue";
import StudioProgrammed from "./studio/StudioProgrammed.vue";
import StudioSettings from "./studio/StudioSettings.vue";
import StudioVersions from "./studio/StudioVersions.vue";

const auth = useAuthStore();
const route = useRoute();
const router = useRouter();
const canEdit = computed(() => auth.isAdmin);

function asked(value: unknown): string | null {
  return typeof value === "string" && value !== "" ? value : null;
}

const methodology = ref<string | null>(asked(route.query.methodology));
const picked = ref<string>(
  `${asked(route.query.kind) ?? "commander"}|${asked(route.query.ref) ?? "commander"}`,
);
const pentest = ref<string | null>(asked(route.query.pentest));
const level = ref<Level>("test");
const tab = ref<"programmed" | "settings" | "versions" | "dry-run">("programmed");

const overview = ref<AgentsOverview | null>(null);
const pentests = ref<PentestSummary[]>([]);
const agent = ref<StudioAgent | null>(null);
const config = ref<StudioConfig | null>(null);
const state = ref<"loading" | "empty" | "error" | "ready">("loading");
const failure = ref("");
const configFailure = ref("");
const notice = ref("");
const noticeOpen = ref(false);

const kind = computed(() => picked.value.slice(0, picked.value.indexOf("|")));
const ref_ = computed(() => picked.value.slice(picked.value.indexOf("|") + 1));

/** Every agent under the commander, as the choices of the picker. */
function agentChoices(root: AgentNode) {
  const items = [
    {
      title: root.name,
      props: { subtitle: "Plans and ends the mission" },
      value: "commander|commander",
    },
  ];
  for (const category of root.children) {
    items.push({
      title: `${category.name} (category)`,
      props: { subtitle: category.id },
      value: `category|${category.id}`,
    });
    for (const one of category.children) {
      items.push({
        title: `${one.id} ${one.name}`,
        props: { subtitle: category.name },
        value: `test|${one.id}`,
      });
    }
  }
  return items;
}

function levelItems(agentKind: string) {
  return levelsFor(agentKind).map((one) => ({
    title: levelTitle(one),
    value: one,
    props: { disabled: one === "pentest" && pentest.value === null },
  }));
}

function tell(message: string) {
  notice.value = message;
  noticeOpen.value = true;
}

// A choice made quickly must not show the answer to an older one.
let latest = 0;
async function loadAgent() {
  const mine = ++latest;
  try {
    // Pickers and agents only exist once the overview has named a methodology.
    const query = new URLSearchParams({
      kind: kind.value,
      ref: ref_.value,
      methodology: String(methodology.value),
    });
    if (pentest.value) query.set("pentest", pentest.value);
    const found = await api<StudioAgent>("GET", `/api/agents/studio/agent?${query.toString()}`);
    if (mine !== latest) return;
    agent.value = found;
    // The level must be one this agent has, and the pentest level needs a pentest to be picked.
    const unpicked = level.value === "pentest" && pentest.value === null;
    if (unpicked || !levelsFor(found.kind).includes(level.value)) {
      level.value = found.kind === "category" ? "category" : "test";
    }
    if (!found.model_driven && found.kind === "commander") tab.value = "programmed";
    state.value = "ready";
    await loadConfig(mine);
  } catch (error) {
    if (mine !== latest) return;
    failure.value = describe(error);
    state.value = "error";
  }
}

async function loadConfig(mine: number) {
  config.value = null;
  configFailure.value = "";
  const found = agent.value;
  const target = found && levelKey(level.value, found, pentest.value);
  if (!found || !target || levelsFor(found.kind).length === 0) return;
  try {
    const answer = await api<StudioConfig>(
      "GET",
      `/api/agents/studio/config/${level.value}/${encodeURIComponent(target)}?methodology=${encodeURIComponent(String(methodology.value))}`,
    );
    if (mine === latest) config.value = answer;
  } catch (error) {
    if (mine === latest) configFailure.value = describe(error);
  }
}

async function load() {
  state.value = "loading";
  const mine = ++latest;
  try {
    const query = methodology.value ? `?methodology=${encodeURIComponent(methodology.value)}` : "";
    const found = await api<AgentsOverview>("GET", `/api/agents/overview${query}`);
    if (mine !== latest) return;
    overview.value = found;
    methodology.value = found.methodology_id;
    if (found.commander === null) {
      state.value = "ready";
      return;
    }
    try {
      pentests.value = await api<PentestSummary[]>("GET", "/api/pentests");
    } catch {
      pentests.value = [];
    }
    await loadAgent();
  } catch (error) {
    if (mine !== latest) return;
    failure.value = describe(error);
    state.value = "error";
  }
}

async function changed(message: string) {
  tell(message);
  await loadAgent();
}

function remember() {
  const query: Record<string, string> = {
    kind: kind.value,
    ref: ref_.value,
    methodology: String(methodology.value),
  };
  if (pentest.value) query.pentest = pentest.value;
  void router.replace({ query });
}

onMounted(load);
watch(picked, () => {
  remember();
  // A page that is loading asks for the agent itself. Asking here too would discard its overview.
  if (state.value !== "loading") void loadAgent();
});
watch(pentest, (next) => {
  const chosen = pentests.value.find((one) => one.id === next);
  if (chosen && chosen.methodology_id !== methodology.value) {
    methodology.value = chosen.methodology_id;
    void load();
  } else {
    void loadAgent();
  }
  remember();
});
watch(level, () => {
  void loadConfig(latest);
});
watch(methodology, (next, before) => {
  if (before !== null && next !== before && overview.value?.methodology_id !== next) {
    picked.value = "commander|commander";
    void load();
  }
});
</script>

<template>
  <v-container>
    <PageHeader
      title="Agent Studio"
      subtitle="See exactly what each agent is programmed with, where every setting comes from, and narrow it with a version you can roll back"
    />

    <StateView
      :state="state"
      title="Could not load Agent Studio"
      :message="failure"
      action-label="Try again"
      @action="load"
    >
      <v-sheet
        v-if="overview && overview.commander === null"
        border
        rounded="lg"
        class="pa-6 text-center"
      >
        <p class="text-body-1">
          No methodology is turned on, so there are no agents to show. Turn one on in Methodologies.
        </p>
      </v-sheet>
      <template v-else-if="overview?.commander">
        <div class="bs-pickers mb-4">
          <v-select
            v-model="methodology"
            :items="overview.methodologies.map((one) => ({ title: one.name, value: one.id }))"
            label="Methodology"
            hide-details
            density="comfortable"
          />
          <v-autocomplete
            v-model="picked"
            :items="agentChoices(overview.commander)"
            label="Agent"
            hide-details
            density="comfortable"
            item-title="title"
            item-value="value"
          >
          </v-autocomplete>
          <v-select
            v-model="pentest"
            :items="pentests.map((one) => ({ title: one.name, value: one.id }))"
            label="Pentest (optional)"
            hint="Show the agent as this pentest would run it"
            persistent-hint
            clearable
            density="comfortable"
          />
        </div>

        <template v-if="agent">
          <v-tabs v-model="tab" class="mb-4" aria-label="Agent Studio sections">
            <v-tab value="programmed">Programmed with</v-tab>
            <v-tab v-if="levelItems(agent.kind).length > 0" value="settings">Settings</v-tab>
            <v-tab v-if="levelItems(agent.kind).length > 0" value="versions">Versions</v-tab>
            <v-tab v-if="agent.kind === 'test'" value="dry-run">Dry run</v-tab>
          </v-tabs>

          <StudioProgrammed v-if="tab === 'programmed'" :agent="agent" />

          <template v-else-if="tab === 'settings' || tab === 'versions'">
            <v-select
              v-model="level"
              :items="levelItems(agent.kind)"
              label="Level"
              hint="Where the setting applies. A pentest level needs a pentest above."
              persistent-hint
              density="comfortable"
              class="bs-level mb-4"
            />
            <v-alert v-if="configFailure" type="error" variant="tonal" role="alert">
              {{ configFailure }}
            </v-alert>
            <v-skeleton-loader v-else-if="config === null" type="paragraph, paragraph" />
            <StudioSettings
              v-else-if="tab === 'settings'"
              :agent="agent"
              :config="config"
              :level="level"
              :methodology="String(methodology)"
              :can-edit="canEdit"
              @saved="changed"
            />
            <StudioVersions
              v-else
              :config="config"
              :level="level"
              :methodology="String(methodology)"
              :can-edit="canEdit"
              @saved="changed"
            />
          </template>

          <StudioDryRun
            v-else-if="tab === 'dry-run'"
            :agent="agent"
            :pentests="pentests"
            :pentest="pentest"
          />
        </template>
      </template>
    </StateView>

    <v-snackbar v-model="noticeOpen" timeout="5000" role="status">{{ notice }}</v-snackbar>
  </v-container>
</template>

<style scoped>
.bs-pickers {
  display: grid;
  gap: 1rem;
  grid-template-columns: repeat(auto-fit, minmax(min(16rem, 100%), 1fr));
}
.bs-level {
  max-width: 28rem;
}
</style>
