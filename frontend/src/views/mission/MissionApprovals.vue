<script setup lang="ts">
import { words } from "../../missionControl";
import type { MissionStep, MissionTask } from "../../api/types";

// The steps that wait for a person. A step runs only after it passes the checks again, so saying
// yes here never skips them.
const props = defineProps<{
  steps: MissionStep[];
  tasks: MissionTask[];
  canEdit: boolean;
  busy: boolean;
}>();
const emit = defineEmits<{ act: [path: string] }>();

const nameOf = (taskId: string) => props.tasks.find((one) => one.id === taskId)?.name ?? "A test";
</script>

<template>
  <v-card border class="mb-4" aria-label="Steps waiting for approval" data-test="approvals">
    <v-card-item
      title="Waiting for you"
      subtitle="A step runs only after it passes the checks again"
    />
    <v-list>
      <v-list-item
        v-for="step in steps"
        :key="step.id"
        :title="`${nameOf(step.task_id)}: ${step.tool}`"
        :subtitle="words(step.request)"
      >
        <template v-if="canEdit" #append>
          <v-btn
            size="small"
            color="primary"
            variant="tonal"
            :disabled="busy"
            :aria-label="`Approve step ${step.seq}`"
            @click="emit('act', `steps/${step.id}/approve`)"
          >
            Approve
          </v-btn>
          <v-btn
            size="small"
            class="ml-2"
            variant="tonal"
            :disabled="busy"
            :aria-label="`Deny step ${step.seq}`"
            @click="emit('act', `steps/${step.id}/deny`)"
          >
            Deny
          </v-btn>
        </template>
      </v-list-item>
    </v-list>
  </v-card>
</template>
