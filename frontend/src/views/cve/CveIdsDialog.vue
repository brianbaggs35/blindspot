<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { describe } from "../../api/client";
import FormDialog from "../../components/FormDialog.vue";
import { parseIds } from "../../cve";

// Type the CVE ids of a finding (any mix of spaces, commas and lines). An id that is not a CVE id
// is named, so it can be fixed before anything is saved.
const props = defineProps<{ ids: string[]; save: (ids: string[]) => Promise<void> }>();
const open = defineModel<boolean>({ required: true });

const text = ref("");
const busy = ref(false);
const failure = ref("");
const parsed = computed(() => parseIds(text.value));

watch(open, (now) => {
  if (!now) return;
  text.value = props.ids.join("\n");
  failure.value = "";
});

async function submit() {
  if (parsed.value.bad.length > 0) return;
  busy.value = true;
  failure.value = "";
  try {
    await props.save(parsed.value.ids);
    open.value = false;
  } catch (error) {
    failure.value = describe(error);
  } finally {
    busy.value = false;
  }
}
</script>

<template>
  <FormDialog
    v-model="open"
    title="Set the CVEs of this finding"
    submit-label="Save"
    :busy="busy"
    :error="failure"
    :submit-disabled="parsed.bad.length > 0"
    :width="560"
    @submit="submit"
  >
    <v-textarea
      v-model="text"
      label="CVE ids"
      rows="5"
      auto-grow
      hint="One per line, or separated by commas. For example CVE-2021-44228."
      persistent-hint
      :error-messages="parsed.bad.length > 0 ? `Not a CVE id: ${parsed.bad.join(', ')}` : []"
    />
  </FormDialog>
</template>
