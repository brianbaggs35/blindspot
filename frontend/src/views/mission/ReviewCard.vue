<script setup lang="ts">
import { mdiCheck } from "@mdi/js";
import { computed } from "vue";
import type { MissionTask } from "../../api/types";
import { statusWord } from "../../missionControl";

// A category is finished and the mission waits for a person to look at what it found before the
// next one starts. Approving carries on; cancelling the mission is the way to say no.
const props = defineProps<{
  pentestId: string;
  category: string;
  tasks: MissionTask[];
  canEdit: boolean;
  busy: boolean;
}>();
const emit = defineEmits<{ approve: [] }>();

// What an agent may conclude; anything else is where the task itself got to.
const WORDS: Record<string, string> = {
  passed: "Passed",
  finding: "Finding",
  blocked: "Blocked",
  not_applicable: "Not applicable",
};
const COLORS: Record<string, string> = { passed: "success", finding: "warning", failed: "error" };

const found = computed(() =>
  props.tasks.find((one) => one.kind === "category" && one.ref === props.category),
);

/** How a test ended: what its agent concluded, or else where the task got to. */
function resultOf(test: MissionTask): string {
  const concluded = test.outcome?.["status"];
  return typeof concluded === "string" ? concluded : test.status;
}

const tests = computed(() =>
  props.tasks
    .filter((one) => one.parent_id === found.value?.id)
    .map((test) => ({ test, result: resultOf(test) })),
);

const findings = computed(() => {
  const count = found.value?.outcome?.["findings"];
  return typeof count === "number" ? count : 0;
});
</script>

<template>
  <v-card border class="mb-4" aria-label="Category waiting for your review" data-test="review">
    <v-card-item :title="`Review ${category}`">
      <template #subtitle>
        <span class="text-wrap">
          {{ found?.name ?? "This category" }} is finished. The next category starts when you
          approve it.
        </span>
      </template>
    </v-card-item>
    <v-card-text>
      <p class="mb-3">
        {{ findings }} {{ findings === 1 ? "finding" : "findings" }} from {{ tests.length }}
        {{ tests.length === 1 ? "test" : "tests" }}.
        <router-link
          :to="{ name: 'pentest-findings', params: { id: pentestId } }"
          class="text-primary"
        >
          Open the findings
        </router-link>
      </p>
      <ul class="bs-review-tests">
        <li v-for="{ test, result } in tests" :key="test.id">
          <strong>{{ test.ref }}</strong> {{ test.name }}
          <v-chip size="x-small" variant="tonal" class="ml-1" :color="COLORS[result] ?? 'default'">
            {{ WORDS[result] ?? statusWord(result) }}
          </v-chip>
          <p v-if="test.summary" class="text-body-2 text-medium-emphasis">{{ test.summary }}</p>
        </li>
      </ul>
    </v-card-text>
    <v-card-actions v-if="canEdit">
      <v-btn
        color="primary"
        variant="flat"
        :prepend-icon="mdiCheck"
        :disabled="busy"
        @click="emit('approve')"
      >
        Approve and continue
      </v-btn>
    </v-card-actions>
  </v-card>
</template>

<style scoped>
.bs-review-tests {
  list-style: none;
  padding: 0;
}
.bs-review-tests li + li {
  margin-top: 0.75rem;
}
</style>
