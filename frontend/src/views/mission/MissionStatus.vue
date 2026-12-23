<script setup lang="ts">
import { mdiPause, mdiPlay, mdiStop } from "@mdi/js";
import { computed } from "vue";
import { STATUS_COLORS, dollars, duration } from "../../agents";
import type { Mission } from "../../api/types";
import { LINK_WORDS, counted, shareOf, statusWord, type Link } from "../../missionControl";

// Where the mission stands: its status, what it has used of each cap, and the ways to steer it.
// The connection is written too, so a person knows whether what they see is current.
const props = defineProps<{ mission: Mission; link: Link; canEdit: boolean; busy: boolean }>();
const emit = defineEmits<{ act: [path: string] }>();

const FINISHED = new Set(["completed", "cancelled", "failed"]);

function colorOf(share: number): string {
  if (share >= 100) return "error";
  return share >= 80 ? "warning" : "primary";
}

const meters = computed(() => {
  const spent = props.mission.spent;
  const cap = props.mission.budget;
  const rows = [
    {
      key: "steps",
      label: "Steps",
      share: shareOf(spent.steps, cap.steps),
      words: `${String(counted(spent.steps))} of ${String(cap.steps)}`,
    },
    {
      key: "tokens",
      label: "Tokens",
      share: shareOf(spent.tokens, cap.tokens),
      words: `${counted(spent.tokens).toLocaleString("en-US")} of ${cap.tokens.toLocaleString("en-US")}`,
    },
    {
      key: "cost",
      label: "Cost",
      share: shareOf(spent.cost_usd, cap.cost_usd),
      words: `${dollars(counted(spent.cost_usd))} of ${dollars(cap.cost_usd)}`,
    },
    {
      key: "time",
      label: "Time",
      share: shareOf(spent.seconds, cap.seconds),
      words: `${duration(counted(spent.seconds))} of ${duration(cap.seconds)}`,
    },
  ];
  return rows.map((one) => ({
    ...one,
    color: colorOf(one.share),
  }));
});

const pausable = computed(() => props.mission.status === "running");
// A mission held for a review is carried on by approving it, not by resuming.
const resumable = computed(
  () => ["paused", "stopped"].includes(props.mission.status) && !props.mission.review,
);
const cancellable = computed(
  () => !FINISHED.has(props.mission.status) && props.mission.status !== "cancelling",
);
</script>

<template>
  <section aria-label="Mission status" class="mb-4">
    <div class="d-flex flex-wrap align-center ga-2 mb-3">
      <v-chip :color="STATUS_COLORS[mission.status]" variant="tonal" data-test="status">
        {{ statusWord(mission.status) }}
      </v-chip>
      <v-chip variant="outlined" role="status" data-test="link" :data-link="link">
        {{ LINK_WORDS[link] }}
      </v-chip>
      <v-spacer />
      <template v-if="canEdit">
        <v-btn
          v-if="pausable"
          :prepend-icon="mdiPause"
          :disabled="busy"
          @click="emit('act', 'pause')"
        >
          Pause
        </v-btn>
        <v-btn
          v-if="resumable"
          color="primary"
          variant="flat"
          :prepend-icon="mdiPlay"
          :disabled="busy"
          @click="emit('act', 'resume')"
        >
          Resume
        </v-btn>
        <v-btn
          v-if="cancellable"
          color="error"
          variant="tonal"
          :prepend-icon="mdiStop"
          :disabled="busy"
          @click="emit('act', 'cancel')"
        >
          Cancel the mission
        </v-btn>
      </template>
    </div>
    <p v-if="mission.stop_reason" class="text-body-2 mb-3">{{ mission.stop_reason }}</p>
    <ul class="bs-list bs-meters" aria-label="What this mission has used">
      <li v-for="one in meters" :key="one.key" :data-test="`meter-${one.key}`">
        <span class="font-weight-medium">{{ one.label }}</span>
        <v-progress-linear
          :model-value="one.share"
          :color="one.color"
          height="10"
          rounded
          aria-hidden="true"
        />
        <span class="bs-bar-count">{{ one.words }} ({{ one.share }}%)</span>
      </li>
    </ul>
  </section>
</template>
