<script setup lang="ts">
import { ref } from "vue";
import { api, describe } from "../../../api/client";
import type { ToolManifest, ToolParam, ToolPreview } from "../../../api/types";

// The exact command a set of values would make, checked the way a run checks them. Nothing runs.
const props = defineProps<{ manifest: ToolManifest }>();

const values = ref<Record<string, string>>({});
const preview = ref<ToolPreview | null>(null);
const failure = ref("");
const busy = ref(false);

const hint = (param: ToolParam) => {
  if (param.many) return "Separate values with commas.";
  if (param.type === "boolean") return "true or false";
  return param.values ? `One of ${param.values.join(", ")}.` : (param.description ?? "");
};

function typed(param: ToolParam, value: string): unknown {
  if (param.many) {
    return value
      .split(",")
      .map((one) => one.trim())
      .filter((one) => one !== "");
  }
  if (param.type === "integer") return Number(value);
  if (param.type === "boolean") return value.trim() === "true";
  return value;
}

async function show() {
  busy.value = true;
  failure.value = "";
  preview.value = null;
  const typedIn = new Map(Object.entries(values.value));
  const given = Object.entries(props.manifest.params).flatMap(([name, param]) => {
    const value = typedIn.get(name) ?? "";
    return value.trim() === "" ? [] : [[name, typed(param, value)] as const];
  });
  try {
    preview.value = await api<ToolPreview>("POST", `/api/tools/${props.manifest.id}/preview`, {
      values: Object.fromEntries(given),
    });
  } catch (error) {
    failure.value = describe(error);
  } finally {
    busy.value = false;
  }
}
</script>

<template>
  <v-card border class="mb-4" aria-label="Try the command">
    <v-card-item
      title="Try the command"
      subtitle="Type values to see the exact command. Nothing runs."
    />
    <v-card-text>
      <v-form @submit.prevent="show">
        <v-text-field
          v-for="(param, name) in manifest.params"
          :key="name"
          v-model="values[name]"
          :label="String(name)"
          :hint="hint(param)"
          persistent-hint
          class="mb-2"
        />
        <v-btn type="submit" :loading="busy">Show command</v-btn>
      </v-form>
      <v-alert v-if="failure" type="error" variant="tonal" class="mt-3" role="alert">
        {{ failure }}
      </v-alert>
      <pre v-if="preview" class="bs-command mt-3" data-test="command">{{
        preview.argv.join(" ")
      }}</pre>
    </v-card-text>
  </v-card>
</template>

<style scoped>
.bs-command {
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
</style>
