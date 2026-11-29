<script setup lang="ts">
import { computed, ref } from "vue";
import { usd } from "../../providers";
import { BREAKDOWNS, count, dayLabel, latency, rate } from "../../usage";
import type { Breakdown, Figures, UsageSummary } from "../../usage";

// The same figures four ways (and by day): pick how to cut them. The tables are the exact
// numbers behind the chart, for anyone who prefers reading to looking.
const props = defineProps<{ summary: UsageSummary }>();

const by = ref<Breakdown>("provider");

interface Row extends Figures {
  key: string;
  label: string;
}

const rows = computed<Row[]>(() => {
  const found = props.summary;
  switch (by.value) {
    case "day":
      return found.by_day
        .filter((one) => one.calls > 0)
        .map((one) => ({ ...one, key: one.day, label: dayLabel(one.day) }))
        .reverse();
    case "provider":
      return found.by_provider;
    case "model":
      return found.by_model;
    case "agent":
      return found.by_agent;
    case "pentest":
      return found.by_pentest;
  }
});

const title = computed(() => by.value.charAt(0).toUpperCase() + by.value.slice(1));

const headers = computed(() => [
  { title: title.value, key: "label" },
  { title: "Calls", key: "calls", align: "end" as const },
  { title: "Input", key: "input_tokens", align: "end" as const },
  { title: "Output", key: "output_tokens", align: "end" as const },
  { title: "Cache read", key: "cache_read_tokens", align: "end" as const },
  { title: "Cache write", key: "cache_write_tokens", align: "end" as const },
  { title: "Cache hit", key: "cache_hit_rate", align: "end" as const },
  { title: "Latency", key: "avg_latency_ms", align: "end" as const },
  { title: "Cost", key: "cost_usd", align: "end" as const },
]);
</script>

<template>
  <section aria-labelledby="usage-table-title" class="mb-6">
    <div class="d-flex flex-wrap align-center ga-3 mb-3">
      <h2 id="usage-table-title" class="text-subtitle-1 font-weight-medium">Breakdown</h2>
      <v-btn-toggle
        v-model="by"
        mandatory
        density="comfortable"
        variant="outlined"
        divided
        aria-label="Break down by"
      >
        <v-btn v-for="one in BREAKDOWNS" :key="one.value" :value="one.value">{{ one.title }}</v-btn>
      </v-btn-toggle>
    </div>
    <v-data-table
      :headers="headers"
      :items="rows"
      item-value="key"
      density="comfortable"
      :aria-label="`Usage by ${title.toLowerCase()}`"
      no-data-text="No model calls in this range."
      :sort-by="[{ key: 'cost_usd', order: 'desc' }]"
      :sort-raw="false"
    >
      <template #[`item.calls`]="{ value }">{{ count(value as number) }}</template>
      <template #[`item.input_tokens`]="{ value }">{{ count(value as number) }}</template>
      <template #[`item.output_tokens`]="{ value }">{{ count(value as number) }}</template>
      <template #[`item.cache_read_tokens`]="{ value }">{{ count(value as number) }}</template>
      <template #[`item.cache_write_tokens`]="{ value }">{{ count(value as number) }}</template>
      <template #[`item.cache_hit_rate`]="{ value }">{{ rate(value as number | null) }}</template>
      <template #[`item.avg_latency_ms`]="{ value }">{{ latency(value as number) }}</template>
      <template #[`item.cost_usd`]="{ item }">
        {{ usd(item.cost_usd) }}
        <span v-if="item.unpriced_calls > 0" class="text-medium-emphasis">
          (+{{ item.unpriced_calls }} unpriced)
        </span>
      </template>
    </v-data-table>
  </section>
</template>
