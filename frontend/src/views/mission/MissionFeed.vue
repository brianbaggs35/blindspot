<script setup lang="ts">
import { computed } from "vue";
import { describeEvent } from "../../agents";
import type { MissionEvent } from "../../api/types";
import { formatWhen } from "../../format";

// What happens, as it happens: the newest event first.
const SHOWN = 50;
const props = defineProps<{ events: MissionEvent[]; live: boolean }>();
const recent = computed(() => props.events.slice(-SHOWN).toReversed());
</script>

<template>
  <section aria-labelledby="mission-feed" class="mb-6">
    <h2 id="mission-feed" class="text-subtitle-1 font-weight-medium mb-2">Activity</h2>
    <p v-if="events.length === 0" class="text-body-2" data-test="no-feed">
      {{ live ? "Nothing has happened yet." : "Nothing was recorded." }}
    </p>
    <ol v-else class="bs-list bs-feed" aria-label="Mission activity, newest first">
      <li v-for="event in recent" :key="event.id">
        <time class="text-caption text-medium-emphasis">{{ formatWhen(event.created_at) }}</time>
        {{ describeEvent(event) }}
      </li>
    </ol>
  </section>
</template>
