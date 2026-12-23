<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { api, describe } from "../../api/client";
import type { AuditDetail, AuditEvent } from "../../api/types";
import { actionLabel, targetPage, valueText } from "../../audit";
import { browserName, formatWhen } from "../../format";

// Everything recorded about one event, and what can be found out about it now.
const props = defineProps<{ event: AuditEvent }>();
const open = defineModel<boolean>({ required: true });

const found = ref<AuditDetail | null>(null);
const failure = ref("");

let latest = 0;
async function load() {
  const mine = ++latest;
  found.value = null;
  failure.value = "";
  try {
    const detail = await api<AuditDetail>("GET", `/api/audit/${props.event.id}`);
    if (mine === latest) found.value = detail;
  } catch (error) {
    if (mine === latest) failure.value = describe(error);
  }
}

// Immediate, because the page mounts this dialog already open, the first time an entry is chosen.
watch(
  [open, () => props.event.id],
  ([isOpen]) => {
    if (isOpen) void load();
  },
  { immediate: true },
);

const who = computed(() => {
  const { actor_name, actor_id } = props.event;
  const name = actor_name ?? "Nobody signed in";
  if (found.value === null || actor_id === null) return name;
  const role = found.value.actor_role;
  return role === null ? `${name} (account since removed)` : `${name} (now ${role})`;
});

const about = computed(() => {
  const { target_type, target_id } = props.event;
  if (target_type === null) return null;
  return {
    kind: target_type.replace("_", " "),
    name: found.value?.target_name ?? null,
    id: target_id,
    page: targetPage(props.event),
  };
});

const details = computed(() => Object.entries(props.event.detail ?? {}));
const record = computed(() => JSON.stringify(found.value ?? props.event, null, 2));
</script>

<template>
  <v-dialog v-model="open" max-width="720" scrollable :aria-label="actionLabel(event.action)">
    <v-card>
      <v-card-title class="text-wrap">{{ actionLabel(event.action) }}</v-card-title>
      <v-card-text>
        <v-alert v-if="failure" type="warning" variant="tonal" class="mb-4" role="alert">
          {{ failure }} What the list already had is shown.
        </v-alert>
        <dl class="bs-event text-body-2 mb-4">
          <dt>Outcome</dt>
          <dd>{{ event.outcome === "success" ? "Succeeded" : "Failed" }}</dd>
          <dt>When</dt>
          <dd>{{ formatWhen(event.created_at) }} ({{ event.created_at }})</dd>
          <dt>Who</dt>
          <dd>{{ who }}</dd>
          <dt>Account id</dt>
          <dd>{{ event.actor_id ?? "None" }}</dd>
          <dt>Address</dt>
          <dd>{{ event.ip_address ?? "Not recorded" }}</dd>
          <dt>Browser</dt>
          <dd>
            <template v-if="event.user_agent !== null">
              {{ browserName(event.user_agent) }}
              <span class="d-block text-medium-emphasis">{{ event.user_agent }}</span>
            </template>
            <template v-else>Not recorded</template>
          </dd>
          <template v-if="about">
            <dt>About</dt>
            <dd>
              <span class="text-capitalize">{{ about.kind }}</span>
              {{ about.name }}
              <span class="d-block text-medium-emphasis">{{ about.id }}</span>
              <router-link v-if="about.page" :to="about.page" class="text-primary"
                >Open its page</router-link
              >
            </dd>
          </template>
          <dt>Action code</dt>
          <dd>{{ event.action }}</dd>
          <dt>Event id</dt>
          <dd>{{ event.id }}</dd>
        </dl>

        <h2 class="text-subtitle-1 mb-1">Details</h2>
        <dl v-if="details.length > 0" class="bs-event text-body-2 mb-4">
          <template v-for="[key, value] in details" :key="key">
            <dt>{{ key }}</dt>
            <dd class="bs-value">{{ valueText(value) }}</dd>
          </template>
        </dl>
        <p v-else class="text-body-2 mb-4">Nothing more was recorded.</p>

        <details>
          <summary class="text-body-2">The whole record</summary>
          <pre class="bs-record text-body-2 mt-2">{{ record }}</pre>
        </details>
      </v-card-text>
      <v-card-actions>
        <v-spacer />
        <v-btn @click="open = false">Close</v-btn>
      </v-card-actions>
    </v-card>
  </v-dialog>
</template>

<style scoped>
.bs-event {
  display: grid;
  grid-template-columns: max-content minmax(0, 1fr);
  gap: 0.25rem 1rem;
}
.bs-event dt {
  font-weight: 600;
}
.bs-event dd {
  overflow-wrap: anywhere;
}
.bs-value,
.bs-record {
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
/* On a phone two columns leave the values a few characters wide, so each goes under its name. */
@media (max-width: 599px) {
  .bs-event {
    grid-template-columns: minmax(0, 1fr);
    gap: 0;
  }
  .bs-event dd {
    margin-bottom: 0.5rem;
  }
}
</style>
