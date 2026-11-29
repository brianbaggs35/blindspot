<script setup lang="ts">
import { computed } from "vue";
import { usd } from "../../providers";
import { dayLabel } from "../../usage";
import type { Day } from "../../usage";

// The cost of each day as a bar. The bars are for the eye; each day's figures are also written for
// a screen reader, and the "Day" table below has the same numbers.
const props = defineProps<{ days: Day[] }>();

const dearest = computed(() => Math.max(0, ...props.days.map((one) => Number(one.cost_usd))));

function height(day: Day): string {
  const cost = Number(day.cost_usd);
  if (dearest.value === 0 || cost === 0) return "0%";
  return `${String(Math.max(2, Math.round((cost / dearest.value) * 100)))}%`;
}
</script>

<template>
  <v-card variant="outlined" class="mb-6" aria-labelledby="usage-chart">
    <v-card-title id="usage-chart" tag="h2" class="text-subtitle-1">Cost per day</v-card-title>
    <v-card-text>
      <p v-if="dearest === 0" class="text-body-2 text-medium-emphasis" data-test="chart-empty">
        Nothing was spent in this range.
      </p>
      <ol v-else class="bs-chart" aria-label="Estimated cost per day">
        <li
          v-for="day in days"
          :key="day.day"
          :title="`${dayLabel(day.day)}: ${usd(day.cost_usd)}`"
        >
          <span class="bs-chart-bar" :style="{ height: height(day) }" aria-hidden="true" />
          <span class="sr-only">
            {{ dayLabel(day.day) }}: {{ usd(day.cost_usd) }}, {{ day.calls }}
            {{ day.calls === 1 ? "call" : "calls" }}
          </span>
        </li>
      </ol>
      <p v-if="dearest > 0" class="text-caption text-medium-emphasis mt-2">
        Each bar is one UTC day; the tallest is {{ usd(String(dearest)) }}.
      </p>
    </v-card-text>
  </v-card>
</template>
