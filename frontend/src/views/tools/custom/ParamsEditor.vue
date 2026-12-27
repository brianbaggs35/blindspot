<script setup lang="ts">
import { mdiDelete, mdiPlus } from "@mdi/js";
import { PARAM_TYPES, type ParamRow, canBeList, newParam } from "../../../toolForm";

// The values the tool takes, each with the kind that decides how it is checked.
const rows = defineModel<ParamRow[]>({ required: true });

const add = () => {
  rows.value = [...rows.value, newParam()];
};
const remove = (row: ParamRow) => {
  rows.value = rows.value.filter((one) => one.key !== row.key);
};
const YES_NO = [
  { value: "true", title: "Yes" },
  { value: "false", title: "No" },
];
</script>

<template>
  <div>
    <fieldset v-for="(row, index) in rows" :key="row.key" class="bs-row">
      <legend class="text-subtitle-2">Value {{ index + 1 }}</legend>
      <div class="bs-grid">
        <v-text-field
          v-model="row.name"
          label="Name"
          hint="Lower case, used as {name} in the command."
          persistent-hint
        />
        <v-select
          v-model="row.type"
          :items="PARAM_TYPES"
          item-title="title"
          item-value="value"
          label="Kind"
        />
        <v-text-field v-model="row.description" label="What it is (optional)" />
        <v-text-field
          v-if="row.type === 'enum'"
          v-model="row.values"
          label="Choices"
          hint="Separate choices with commas."
          persistent-hint
        />
        <v-select
          v-if="row.type === 'boolean' && !row.required"
          v-model="row.fallback"
          :items="YES_NO"
          item-title="title"
          item-value="value"
          label="Default"
          clearable
        />
        <v-text-field
          v-else-if="!row.required && !(row.many && canBeList(row.type))"
          v-model="row.fallback"
          label="Default (optional)"
        />
      </div>
      <div class="d-flex flex-wrap ga-4 align-center">
        <v-checkbox v-model="row.required" label="Required" hide-details />
        <v-checkbox
          v-if="canBeList(row.type)"
          v-model="row.many"
          label="A list of values"
          hide-details
        />
        <v-spacer />
        <v-btn
          variant="text"
          :prepend-icon="mdiDelete"
          :aria-label="`Remove value ${index + 1}`"
          @click="remove(row)"
        >
          Remove
        </v-btn>
      </div>
    </fieldset>
    <v-btn :prepend-icon="mdiPlus" @click="add">Add a value</v-btn>
  </div>
</template>

<style scoped>
.bs-row {
  border: 0;
  margin-block-end: 1rem;
  padding: 0;
}
.bs-grid {
  display: grid;
  gap: 0.75rem;
  grid-template-columns: repeat(auto-fit, minmax(min(15rem, 100%), 1fr));
}
</style>
