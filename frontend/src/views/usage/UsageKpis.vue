<script setup lang="ts">
import {
  mdiCashMultiple,
  mdiDatabaseArrowDownOutline,
  mdiPhoneInTalk,
  mdiTimerOutline,
} from "@mdi/js";
import { count, latency, rate, tokensOf } from "../../usage";
import type { Figures } from "../../usage";
import { usd } from "../../providers";

// The four numbers that answer "what did the AI do and cost": money, calls, tokens and the cache.
defineProps<{ totals: Figures; days: number }>();
</script>

<template>
  <div class="bs-kpis">
    <v-card variant="outlined" class="bs-dash-card" aria-labelledby="kpi-cost">
      <v-card-title id="kpi-cost" tag="h2" class="d-flex align-center ga-2 text-subtitle-1">
        <v-icon :icon="mdiCashMultiple" aria-hidden="true" />
        Estimated cost
      </v-card-title>
      <v-card-text>
        <p class="text-h4 font-weight-bold" data-test="kpi-cost">{{ usd(totals.cost_usd) }}</p>
        <p class="text-body-2 text-medium-emphasis">
          Last {{ days }} days<template v-if="totals.unpriced_calls > 0">
            · {{ count(totals.unpriced_calls) }}
            {{ totals.unpriced_calls === 1 ? "call has" : "calls have" }} no known price
          </template>
        </p>
      </v-card-text>
    </v-card>
    <v-card variant="outlined" class="bs-dash-card" aria-labelledby="kpi-calls">
      <v-card-title id="kpi-calls" tag="h2" class="d-flex align-center ga-2 text-subtitle-1">
        <v-icon :icon="mdiPhoneInTalk" aria-hidden="true" />
        Calls
      </v-card-title>
      <v-card-text>
        <p class="text-h4 font-weight-bold" data-test="kpi-calls">{{ count(totals.calls) }}</p>
        <p class="text-body-2 text-medium-emphasis">Model calls by agents and the chat</p>
      </v-card-text>
    </v-card>
    <v-card variant="outlined" class="bs-dash-card" aria-labelledby="kpi-tokens">
      <v-card-title id="kpi-tokens" tag="h2" class="d-flex align-center ga-2 text-subtitle-1">
        <v-icon :icon="mdiDatabaseArrowDownOutline" aria-hidden="true" />
        Tokens
      </v-card-title>
      <v-card-text>
        <p class="text-h4 font-weight-bold" data-test="kpi-tokens">{{ count(tokensOf(totals)) }}</p>
        <p class="text-body-2 text-medium-emphasis">
          {{ count(totals.input_tokens) }} in · {{ count(totals.output_tokens) }} out
          <template v-if="totals.thinking_tokens > 0">
            · {{ count(totals.thinking_tokens) }} thinking
          </template>
        </p>
      </v-card-text>
    </v-card>
    <v-card variant="outlined" class="bs-dash-card" aria-labelledby="kpi-cache">
      <v-card-title id="kpi-cache" tag="h2" class="d-flex align-center ga-2 text-subtitle-1">
        <v-icon :icon="mdiTimerOutline" aria-hidden="true" />
        Cache hit rate
      </v-card-title>
      <v-card-text>
        <p class="text-h4 font-weight-bold" data-test="kpi-cache">
          {{ rate(totals.cache_hit_rate) }}
        </p>
        <p class="text-body-2 text-medium-emphasis">
          {{ count(totals.cache_read_tokens) }} tokens read from the cache ·
          {{ latency(totals.avg_latency_ms) }} average per call
        </p>
      </v-card-text>
    </v-card>
  </div>
</template>
