<script setup lang="ts">
import { computed } from "vue";
import { STATUS_COLORS } from "../../agents";
import type { MissionStep, MissionTask } from "../../api/types";
import { statusWord, words } from "../../missionControl";

// Every tool call the agents asked for, newest first: what was asked, and how the checks and the
// run ended. Only the latest are drawn; the mission's own log has them all.
const SHOWN = 100;
const props = defineProps<{ steps: MissionStep[]; tasks: MissionTask[] }>();

const nameOf = (taskId: string) => props.tasks.find((one) => one.id === taskId)?.name ?? "A test";
const latest = computed(() => props.steps.slice(-SHOWN).toReversed());
const hidden = computed(() => Math.max(0, props.steps.length - SHOWN));
</script>

<template>
  <section aria-labelledby="mission-calls" class="mb-6">
    <h2 id="mission-calls" class="text-subtitle-1 font-weight-medium mb-2">Tool calls</h2>
    <p v-if="steps.length === 0" class="text-body-2" data-test="no-calls">
      No agent has asked for a tool yet.
    </p>
    <div v-else class="bs-scroll">
      <table class="bs-table">
        <caption class="sr-only">
          Tool calls, newest first
        </caption>
        <thead>
          <tr>
            <th scope="col">Step</th>
            <th scope="col">Test</th>
            <th scope="col">Tool and arguments</th>
            <th scope="col">Status</th>
            <th scope="col">Checks</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="step in latest" :key="step.id">
            <td data-label="Step">{{ step.seq }}</td>
            <td data-label="Test">{{ nameOf(step.task_id) }}</td>
            <td data-label="Tool and arguments">
              <strong>{{ step.tool }}</strong>
              <span class="d-block text-caption text-medium-emphasis">{{
                words(step.request)
              }}</span>
            </td>
            <td data-label="Status">
              <v-chip size="x-small" :color="STATUS_COLORS[step.status]" variant="tonal">
                {{ statusWord(step.status) }}
              </v-chip>
            </td>
            <td data-label="Checks">
              {{ step.note || String(step.verdict?.["reason"] ?? "") || "—" }}
            </td>
          </tr>
        </tbody>
      </table>
    </div>
    <p v-if="hidden > 0" class="text-caption mt-2">
      {{ hidden }} earlier {{ hidden === 1 ? "call is" : "calls are" }} not shown.
    </p>
  </section>
</template>
