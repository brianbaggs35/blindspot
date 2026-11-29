<script setup lang="ts">
import { ref, watch } from "vue";
import { describe } from "../../api/client";
import FormDialog from "../../components/FormDialog.vue";

// Set the NVD API key. It is sealed on the server and only its last four characters are shown
// again; leaving the field empty and saving removes it.
const props = defineProps<{ save: (key: string | null) => Promise<void> }>();
const open = defineModel<boolean>({ required: true });

const key = ref("");
const busy = ref(false);
const failure = ref("");

watch(open, (now) => {
  if (!now) return;
  key.value = "";
  failure.value = "";
});

async function submit() {
  busy.value = true;
  failure.value = "";
  try {
    await props.save(key.value.trim() === "" ? null : key.value.trim());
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
    title="NVD API key"
    submit-label="Save"
    :busy="busy"
    :error="failure"
    @submit="submit"
  >
    <p class="text-body-2 mb-4">
      A key raises NVD's limit from 5 requests to 50 in 30 seconds. Request one for free on the NVD
      site. Leave the field empty to remove the key.
    </p>
    <v-text-field
      v-model="key"
      label="API key"
      type="password"
      autocomplete="off"
      spellcheck="false"
    />
  </FormDialog>
</template>
