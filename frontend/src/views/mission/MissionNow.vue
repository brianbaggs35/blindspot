<script setup lang="ts">
import { computed } from "vue";
import { STATUS_COLORS } from "../../agents";
import type { Mission, MissionStep, MissionTask } from "../../api/types";
import { statusWord } from "../../missionControl";
import { headline, isMoving, nowDoing, progressOf } from "../../progress";

// How far the mission has got and what each agent is doing at this moment, so a person does not
// have to read the table of tool calls to know what is going on.
const props = defineProps<{ mission: Mission; tasks: MissionTask[]; steps: MissionStep[] }>();

const progress = computed(() => progressOf(props.tasks));
const doing = computed(() => nowDoing(props.tasks, props.steps));
const line = computed(() =>
  headline(props.mission.status, progress.value, doing.value, props.mission.review),
);
const moving = computed(() => isMoving(props.mission.status));
</script>

<template>
  <section aria-labelledby="mission-now" class="mb-6" data-test="now">
    <h2 id="mission-now" class="text-subtitle-1 font-weight-medium mb-2">Progress</h2>
    <v-card border>
      <v-card-text>
        <output class="text-body-1 mb-3 d-block" aria-label="Progress" data-test="headline">{{
          line
        }}</output>
        <v-progress-linear
          :model-value="progress.percent"
          :indeterminate="moving && progress.total === 0"
          :color="STATUS_COLORS[mission.status]"
          height="12"
          rounded
          :aria-label="`${String(progress.percent)} percent of the tests are finished`"
        />
        <ul class="bs-list d-flex flex-wrap ga-2 mt-3" aria-label="Test counts">
          <li>
            <v-chip size="small" variant="tonal" color="success">{{ progress.done }} done</v-chip>
          </li>
          <li>
            <v-chip size="small" variant="tonal" color="primary">
              {{ progress.running }} running
            </v-chip>
          </li>
          <li v-if="progress.waiting > 0">
            <v-chip size="small" variant="tonal" color="warning">
              {{ progress.waiting }} waiting for a person
            </v-chip>
          </li>
          <li v-if="progress.failed > 0">
            <v-chip size="small" variant="tonal" color="error">{{ progress.failed }} failed</v-chip>
          </li>
          <li>
            <v-chip size="small" variant="tonal">
              {{ progress.findings }} {{ progress.findings === 1 ? "finding" : "findings" }} so far
            </v-chip>
          </li>
        </ul>
      </v-card-text>
      <v-divider />
      <v-card-text>
        <h3 class="text-body-2 font-weight-medium mb-2">Right now</h3>
        <p v-if="doing.length === 0" class="text-body-2 text-medium-emphasis" data-test="idle">
          {{
            moving
              ? "No test is working at this moment."
              : `The mission is ${statusWord(mission.status).toLowerCase()}, so nothing is working.`
          }}
        </p>
        <ul v-else class="bs-list" aria-label="What each test is doing">
          <li v-for="one in doing" :key="one.task.id" class="mb-2" data-test="doing">
            <strong>{{ one.task.ref }}</strong> {{ one.task.name }}
            <v-chip
              size="x-small"
              variant="tonal"
              :color="STATUS_COLORS[one.task.status]"
              class="ml-1"
            >
              {{ statusWord(one.task.status) }}
            </v-chip>
            <span class="d-block text-body-2 text-medium-emphasis">
              {{ one.line }} · {{ one.steps }} {{ one.steps === 1 ? "step" : "steps" }} so far
            </span>
          </li>
        </ul>
      </v-card-text>
    </v-card>
  </section>
</template>
