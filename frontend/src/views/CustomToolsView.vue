<script setup lang="ts">
import { mdiPlus } from "@mdi/js";
import { computed, onMounted, ref } from "vue";
import { useRouter } from "vue-router";
import { api, describe } from "../api/client";
import type { ToolSetting, ToolSettings } from "../api/types";
import PageHeader from "../components/PageHeader.vue";
import StateView from "../components/StateView.vue";
import { useAuthStore } from "../stores/auth";
import {
  RISK_COLORS,
  RISKS,
  STATUS_COLORS,
  STATUS_LABELS,
  byCategory,
  imageName,
  whereOf,
} from "../tools";

const auth = useAuthStore();
const router = useRouter();

const tools = ref<ToolSetting[]>([]);
const state = ref<"loading" | "error" | "ready">("loading");
const failure = ref("");

const custom = computed(() => tools.value.filter((tool) => tool.origin === "custom"));
const riskTitle = (tool: ToolSetting) => RISKS.find((one) => one.value === tool.risk)?.title;

async function load() {
  state.value = "loading";
  try {
    tools.value = (await api<ToolSettings>("GET", "/api/tools/settings")).tools;
    state.value = "ready";
  } catch (error) {
    failure.value = describe(error);
    state.value = "error";
  }
}

onMounted(load);
</script>

<template>
  <v-container>
    <PageHeader
      title="Custom tools"
      subtitle="Tools you add yourself, run from a Docker image or a program you mounted"
    >
      <template v-if="auth.isAdmin" #actions>
        <v-btn color="primary" :prepend-icon="mdiPlus" to="/tools/custom/new">Add a tool</v-btn>
      </template>
    </PageHeader>
    <StateView
      :state="state === 'ready' && !custom.length ? 'empty' : state"
      :title="state === 'error' ? 'Could not load the tools' : 'No custom tools yet'"
      :message="
        state === 'error'
          ? failure
          : 'Add a tool Blindspot does not ship with, then use it in a test.'
      "
      :action-label="state === 'error' ? 'Try again' : auth.isAdmin ? 'Add a tool' : undefined"
      @action="state === 'error' ? load() : router.push('/tools/custom/new')"
    >
      <section v-for="group in byCategory(custom)" :key="group.value" :aria-label="group.title">
        <h2 class="text-h6 mt-6 mb-3">{{ group.title }}</h2>
        <v-card
          v-for="tool in group.tools"
          :key="tool.id"
          border
          class="mb-3"
          :aria-label="tool.name"
          :to="`/tools/custom/${tool.id}`"
        >
          <v-card-item>
            <v-card-title class="d-flex align-center flex-wrap ga-2">
              <span>{{ tool.name }}</span>
              <code class="text-caption">{{ tool.id }}</code>
              <v-chip size="small" label :color="RISK_COLORS[tool.risk]" variant="tonal">
                {{ riskTitle(tool) }}
              </v-chip>
              <v-chip
                size="small"
                label
                :color="STATUS_COLORS[tool.effective.status]"
                variant="tonal"
              >
                {{ STATUS_LABELS[tool.effective.status] }}
              </v-chip>
            </v-card-title>
            <v-card-subtitle class="text-wrap">{{ tool.explain }}</v-card-subtitle>
          </v-card-item>
          <v-card-text class="bs-address">
            {{ whereOf(tool.effective) }} ·
            {{ tool.image ? imageName(tool.image) : tool.default_binary }}
          </v-card-text>
        </v-card>
      </section>
    </StateView>
  </v-container>
</template>

<style scoped>
.bs-address {
  overflow-wrap: anywhere;
}
</style>
