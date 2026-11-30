<script setup lang="ts">
import { ref, watch } from "vue";
import { api, describe } from "../../api/client";
import type { ReportDraft, ReportOut } from "../../api/types";
import FormDialog from "../../components/FormDialog.vue";
import { TEMPLATE_CHOICES } from "../../reports";

// Write a report, or change its title, template and executive summary.
const props = defineProps<{ pentestId: string; report?: ReportOut | undefined }>();
const open = defineModel<boolean>({ required: true });
const emit = defineEmits<{ saved: [report: ReportOut] }>();

function emptyDraft(): ReportDraft {
  return { title: "", template: "standard", summary: "" };
}

const draft = ref<ReportDraft>(emptyDraft());
const busy = ref(false);
const failure = ref("");

watch(open, (now) => {
  if (!now) return;
  draft.value = props.report
    ? { title: props.report.title, template: props.report.template, summary: props.report.summary }
    : emptyDraft();
  failure.value = "";
});

async function save() {
  busy.value = true;
  failure.value = "";
  try {
    const saved = props.report
      ? await api<ReportOut>("PATCH", `/api/reports/${props.report.id}`, draft.value)
      : await api<ReportOut>("POST", `/api/pentests/${props.pentestId}/reports`, draft.value);
    open.value = false;
    emit("saved", saved);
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
    :title="report ? 'Change the report' : 'Write a report'"
    :submit-label="report ? 'Save' : 'Add the report'"
    :busy="busy"
    :error="failure"
    :submit-disabled="draft.title.trim() === ''"
    @submit="save"
  >
    <v-text-field v-model="draft.title" label="Title" maxlength="200" />
    <v-select v-model="draft.template" :items="TEMPLATE_CHOICES" label="Template" class="mt-3" />
    <v-textarea v-model="draft.summary" label="Executive summary" rows="4" auto-grow class="mt-3" />
  </FormDialog>
</template>
