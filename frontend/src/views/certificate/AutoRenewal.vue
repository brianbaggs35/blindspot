<script setup lang="ts">
import { computed, ref } from "vue";
import { describe } from "../../api/client";
import { saveRenewal, type Renewal } from "../../certificate";
import { formatWhen } from "../../format";

// Whether the certificate is renewed by itself, and how early.
const props = defineProps<{ renewal: Renewal }>();
const emit = defineEmits<{ saved: [] }>();

const automatic = ref(props.renewal.automatic);
const days = ref(String(props.renewal.days_before));
const saving = ref(false);
const failure = ref("");

const chosenDays = computed(() => Number(days.value));
const problem = computed(() => {
  const { min_days: min, max_days: max } = props.renewal;
  return Number.isInteger(chosenDays.value) && chosenDays.value >= min && chosenDays.value <= max
    ? ""
    : `Use a whole number from ${String(min)} to ${String(max)}.`;
});
const changed = computed(
  () =>
    automatic.value !== props.renewal.automatic || chosenDays.value !== props.renewal.days_before,
);

async function save(): Promise<void> {
  if (problem.value !== "" || !changed.value) return;
  saving.value = true;
  failure.value = "";
  try {
    await saveRenewal(automatic.value, chosenDays.value);
    emit("saved");
  } catch (error) {
    failure.value = describe(error);
  } finally {
    saving.value = false;
  }
}
</script>

<template>
  <v-card border flat>
    <v-card-item>
      <h2 class="text-subtitle-1 font-weight-medium">Automatic renewal</h2>
    </v-card-item>
    <v-card-text>
      <form @submit.prevent="save">
        <v-switch v-model="automatic" color="primary" label="Renew the certificate by itself" />
        <v-text-field
          :model-value="days"
          type="number"
          :min="renewal.min_days"
          :max="renewal.max_days"
          label="Days before it expires"
          hint="It is never renewed before a third of its lifetime has passed"
          persistent-hint
          :error-messages="problem"
          :disabled="!automatic"
          class="mb-3"
          @update:model-value="days = String($event)"
        />
        <p class="mb-3" data-test="next-renewal">
          {{
            renewal.next_at
              ? `Next renewal: ${formatWhen(renewal.next_at)}.`
              : "No renewal is planned."
          }}
        </p>
        <v-alert v-if="failure" type="error" variant="tonal" class="mb-3" role="alert">
          {{ failure }}
        </v-alert>
        <v-btn
          type="submit"
          variant="tonal"
          :disabled="problem !== '' || !changed"
          :loading="saving"
        >
          Save
        </v-btn>
      </form>
    </v-card-text>
  </v-card>
</template>
