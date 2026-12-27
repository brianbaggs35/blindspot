<script setup lang="ts">
import { mdiArrowDown, mdiArrowUp, mdiDelete, mdiPlus } from "@mdi/js";
import { type ArgRow, newArg } from "../../../toolForm";

// The command line, one argument to a row, in order. A value is written {name}; a list {name...}.
const rows = defineModel<ArgRow[]>({ required: true });
defineProps<{ names: string[] }>();

const add = () => {
  rows.value = [...rows.value, newArg()];
};
const remove = (row: ArgRow) => {
  rows.value = rows.value.filter((one) => one.key !== row.key);
};

function move(index: number, by: number) {
  const next = [...rows.value];
  next.splice(index + by, 0, ...next.splice(index, 1));
  rows.value = next;
}
</script>

<template>
  <div>
    <div v-for="(row, index) in rows" :key="row.key" class="bs-argument">
      <v-text-field
        v-model="row.text"
        :label="`Argument ${index + 1}`"
        class="bs-text"
        hide-details
      />
      <v-select
        v-model="row.when"
        :items="names"
        label="Only when set"
        clearable
        class="bs-when"
        hide-details
      />
      <v-text-field
        v-if="row.when"
        v-model="row.equals"
        label="And equal to (optional)"
        class="bs-when"
        hide-details
      />
      <div class="d-flex">
        <v-btn
          :icon="mdiArrowUp"
          variant="text"
          :disabled="index === 0"
          :aria-label="`Move argument ${index + 1} up`"
          @click="move(index, -1)"
        />
        <v-btn
          :icon="mdiArrowDown"
          variant="text"
          :disabled="index === rows.length - 1"
          :aria-label="`Move argument ${index + 1} down`"
          @click="move(index, 1)"
        />
        <v-btn
          :icon="mdiDelete"
          variant="text"
          :aria-label="`Remove argument ${index + 1}`"
          @click="remove(row)"
        />
      </div>
    </div>
    <v-btn :prepend-icon="mdiPlus" class="mt-2" @click="add">Add an argument</v-btn>
  </div>
</template>

<style scoped>
.bs-argument {
  align-items: center;
  display: flex;
  flex-wrap: wrap;
  gap: 0.5rem;
  margin-block-end: 0.5rem;
}
.bs-text {
  flex: 2 1 14rem;
}
.bs-when {
  flex: 1 1 10rem;
}
</style>
