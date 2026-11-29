<script setup lang="ts">
import { computed } from "vue";
import { STATUS_COLORS, dollars } from "../../agents";
import type { MissionTask } from "../../api/types";
import { counted, planOf, statusWord } from "../../missionControl";

// The plan as a tree: what the commander said, each category, and each test with its status and
// what it has cost so far.
const props = defineProps<{ tasks: MissionTask[] }>();
const plan = computed(() => planOf(props.tasks));
</script>

<template>
  <section aria-labelledby="mission-plan" class="mb-6">
    <h2 id="mission-plan" class="text-subtitle-1 font-weight-medium mb-2">Plan</h2>
    <p v-if="plan.summary" class="text-body-2 text-medium-emphasis mb-3">{{ plan.summary }}</p>
    <p v-if="plan.categories.length === 0" class="text-body-2" data-test="no-plan">
      The commander has not planned any test yet.
    </p>
    <div v-for="{ category, tests } in plan.categories" :key="category.id" class="mb-3">
      <h3 class="text-body-1 font-weight-medium d-flex flex-wrap align-center ga-2">
        {{ category.name }}
        <v-chip size="x-small" :color="STATUS_COLORS[category.status]" variant="tonal">
          {{ statusWord(category.status) }}
        </v-chip>
      </h3>
      <ul class="bs-list bs-plan" :aria-label="`Tests in ${category.name}`">
        <li v-for="test in tests" :key="test.id">
          <span>
            <strong>{{ test.ref }}</strong> {{ test.name }}
            <v-chip size="x-small" :color="STATUS_COLORS[test.status]" variant="tonal" class="ml-1">
              {{ statusWord(test.status) }}
            </v-chip>
          </span>
          <span class="text-caption text-medium-emphasis">
            {{ counted(test.spent.tokens).toLocaleString("en-US") }} tokens ·
            {{ dollars(counted(test.spent.cost_usd)) }}
          </span>
          <p v-if="test.summary" class="text-body-2 text-medium-emphasis">{{ test.summary }}</p>
        </li>
      </ul>
    </div>
  </section>
</template>
