<script setup lang="ts">
import { mdiArrowLeft, mdiOctagonOutline } from "@mdi/js";
import { computed, onMounted, ref } from "vue";
import { useRoute } from "vue-router";
import { api } from "../api/client";
import type { Pentest } from "../api/types";
import ConfirmDialog from "../components/ConfirmDialog.vue";
import PageHeader from "../components/PageHeader.vue";
import StateView from "../components/StateView.vue";
import { useMissionControl } from "../missionControl";
import { useAuthStore } from "../stores/auth";
import MissionApprovals from "./mission/MissionApprovals.vue";
import MissionCalls from "./mission/MissionCalls.vue";
import MissionFeed from "./mission/MissionFeed.vue";
import MissionNow from "./mission/MissionNow.vue";
import MissionPlan from "./mission/MissionPlan.vue";
import MissionStatus from "./mission/MissionStatus.vue";
import ReviewCard from "./mission/ReviewCard.vue";

// Mission control: one mission, followed live. Anyone signed in can watch; an administrator can
// also approve or deny a step, pause, resume or cancel, and stop every tool with the kill switch.
const auth = useAuthStore();
const route = useRoute();
const pentestId = computed(() => String(route.params["id"]));
const missionId = computed(() => String(route.params["mid"]));

const control = useMissionControl(pentestId, missionId);
const { mission, tasks, steps, feed, waiting, link, failure, loaded, busy, killSwitch } = control;

const pentestName = ref("");
onMounted(async () => {
  try {
    pentestName.value = (await api<Pentest>("GET", `/api/pentests/${pentestId.value}`)).name;
  } catch {
    // The name is only a heading; the mission's own request says what went wrong.
  }
});

const state = computed(() => {
  if (mission.value !== null) return "ready";
  return loaded.value ? "error" : "loading";
});
const stopping = ref(false);
const releasing = ref(false);
</script>

<template>
  <v-container>
    <PageHeader
      title="Mission control"
      :subtitle="pentestName ? `A mission on ${pentestName}` : 'A mission, followed live'"
    >
      <template #actions>
        <v-btn
          variant="text"
          :prepend-icon="mdiArrowLeft"
          :to="{ name: 'pentest-agents', params: { id: pentestId } }"
        >
          Back to the agents
        </v-btn>
        <v-btn
          v-if="auth.isAdmin && !killSwitch"
          color="error"
          variant="flat"
          :prepend-icon="mdiOctagonOutline"
          @click="stopping = true"
        >
          Kill switch
        </v-btn>
      </template>
    </PageHeader>

    <v-alert
      v-if="killSwitch"
      type="error"
      variant="tonal"
      class="mb-4"
      role="alert"
      data-test="kill-switch-on"
    >
      The kill switch is on. No tool runs, for any mission, until an administrator turns it off.
      <template v-if="auth.isAdmin" #append>
        <v-btn variant="outlined" @click="releasing = true">Turn it off</v-btn>
      </template>
    </v-alert>

    <StateView
      :state="state"
      title="Could not load the mission"
      :message="failure"
      action-label="Try again"
      @action="control.reload()"
    >
      <template v-if="mission">
        <v-alert v-if="failure" type="error" variant="tonal" class="mb-3" role="alert">
          {{ failure }}
        </v-alert>
        <MissionStatus
          :mission="mission"
          :link="link"
          :can-edit="auth.isAdmin"
          :busy="busy"
          @act="control.act($event)"
        />
        <ReviewCard
          v-if="mission.review"
          :pentest-id="pentestId"
          :category="mission.review"
          :tasks="tasks"
          :can-edit="auth.isAdmin"
          :busy="busy"
          @approve="control.act('review/approve')"
        />
        <MissionApprovals
          v-if="waiting.length > 0"
          :steps="waiting"
          :tasks="tasks"
          :can-edit="auth.isAdmin"
          :busy="busy"
          @act="control.act($event)"
        />
        <MissionNow :mission="mission" :tasks="tasks" :steps="steps" />
        <MissionPlan :tasks="tasks" />
        <MissionCalls :steps="steps" :tasks="tasks" />
        <MissionFeed :events="feed" :live="link !== 'ended'" />
      </template>
    </StateView>

    <ConfirmDialog
      v-model="stopping"
      title="Stop every tool now?"
      message="Every tool that is running is stopped at once, and no tool runs again, for any mission, until you turn the kill switch off. Missions stop at their next step and can be resumed."
      confirm-label="Stop every tool"
      danger
      :action="() => control.setKillSwitch(true)"
    />
    <ConfirmDialog
      v-model="releasing"
      title="Let tools run again?"
      message="Missions that were stopped stay stopped until someone resumes them."
      confirm-label="Turn the kill switch off"
      :action="() => control.setKillSwitch(false)"
    />
  </v-container>
</template>
