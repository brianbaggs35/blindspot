<script setup lang="ts">
import { mdiArrowDown, mdiArrowUp, mdiChevronDown, mdiChevronUp } from "@mdi/js";
import { computed, ref, watch } from "vue";
import { api, describe } from "../../api/client";
import type { ExecutionOrder, OrderedCategory } from "../../api/types";
import { moved, orderBody } from "../../methodologies";

// The order the agents work through a methodology. It starts as the checklist's own; an
// administrator may set another, one category and one test at a time.
const props = defineProps<{ methodologyId: string; name: string; canEdit: boolean }>();
const emit = defineEmits<{ saved: [message: string] }>();
const open = defineModel<boolean>({ required: true });

const categories = ref<OrderedCategory[]>([]);
const custom = ref(false);
const touched = ref(false);
const shown = ref<string | null>(null);
const busy = ref(false);
const failure = ref("");
const path = computed(() => `/api/methodologies/${props.methodologyId}/order`);

function show(order: ExecutionOrder) {
  categories.value = order.categories;
  custom.value = order.changed;
  touched.value = false;
}

let latest = 0;
async function load() {
  const mine = ++latest;
  categories.value = [];
  shown.value = null;
  failure.value = "";
  busy.value = true;
  try {
    const found = await api<ExecutionOrder>("GET", path.value);
    if (mine === latest) show(found);
  } catch (error) {
    if (mine === latest) failure.value = describe(error);
  } finally {
    if (mine === latest) busy.value = false;
  }
}

// Immediate: a page that opens the dialog as it loads mounts it already open.
watch(
  open,
  (now) => {
    if (now) void load();
  },
  { immediate: true },
);

function moveCategory(at: number, by: number) {
  categories.value = moved(categories.value, at, by);
  touched.value = true;
}

function moveTest(category: OrderedCategory, at: number, by: number) {
  categories.value = categories.value.map((one) =>
    one.id === category.id ? { ...one, tests: moved(one.tests, at, by) } : one,
  );
  touched.value = true;
}

/** Store `body` (an empty one is the checklist's order) and say what happened. */
async function store(body: object, done: string) {
  busy.value = true;
  failure.value = "";
  try {
    show(await api<ExecutionOrder>("PUT", path.value, body));
    emit("saved", done);
  } catch (error) {
    failure.value = describe(error);
  } finally {
    busy.value = false;
  }
}

function save() {
  return store(orderBody(categories.value), `The order for ${props.name} is saved.`);
}

function reset() {
  return store({}, `${props.name} is back to the checklist's order.`);
}
</script>

<template>
  <v-dialog
    v-model="open"
    max-width="720"
    scrollable
    :persistent="busy"
    :aria-label="`Execution order of ${name}`"
  >
    <v-card>
      <v-card-title class="text-wrap">Execution order of {{ name }}</v-card-title>
      <v-card-text>
        <v-alert v-if="failure" type="error" variant="tonal" class="mb-4" role="alert">
          {{ failure }}
        </v-alert>
        <p class="text-body-2 mb-3">
          Agents run one category after the other, and one test after the other inside it, in this
          order.
          {{ custom ? "This is not the checklist's own order." : "This is the checklist's order." }}
          Missions already started keep the order they were planned with.
        </p>
        <v-progress-linear v-if="busy" indeterminate aria-label="Working" />
        <ol class="bs-order">
          <li v-for="(category, at) in categories" :key="category.id">
            <div class="bs-order-row">
              <span class="bs-order-name">{{ category.id }} {{ category.name }}</span>
              <template v-if="canEdit">
                <v-btn
                  :icon="mdiArrowUp"
                  size="small"
                  variant="text"
                  :disabled="busy || at === 0"
                  :aria-label="`Move ${category.name} earlier`"
                  @click="moveCategory(at, -1)"
                />
                <v-btn
                  :icon="mdiArrowDown"
                  size="small"
                  variant="text"
                  :disabled="busy || at === categories.length - 1"
                  :aria-label="`Move ${category.name} later`"
                  @click="moveCategory(at, 1)"
                />
              </template>
              <v-btn
                :icon="shown === category.id ? mdiChevronUp : mdiChevronDown"
                size="small"
                variant="text"
                :aria-expanded="shown === category.id"
                :aria-label="`Tests of ${category.name}`"
                @click="shown = shown === category.id ? null : category.id"
              />
            </div>
            <ol v-if="shown === category.id" class="bs-order">
              <li v-for="(test, place) in category.tests" :key="test.id">
                <div class="bs-order-row">
                  <span class="bs-order-name text-body-2">{{ test.id }} {{ test.name }}</span>
                  <template v-if="canEdit">
                    <v-btn
                      :icon="mdiArrowUp"
                      size="x-small"
                      variant="text"
                      :disabled="busy || place === 0"
                      :aria-label="`Move ${test.name} earlier`"
                      @click="moveTest(category, place, -1)"
                    />
                    <v-btn
                      :icon="mdiArrowDown"
                      size="x-small"
                      variant="text"
                      :disabled="busy || place === category.tests.length - 1"
                      :aria-label="`Move ${test.name} later`"
                      @click="moveTest(category, place, 1)"
                    />
                  </template>
                </div>
              </li>
            </ol>
          </li>
        </ol>
      </v-card-text>
      <v-card-actions class="flex-wrap">
        <v-btn v-if="canEdit && custom" :disabled="busy" @click="reset">
          Use the checklist's order
        </v-btn>
        <v-spacer />
        <v-btn :disabled="busy" @click="open = false">Close</v-btn>
        <v-btn
          v-if="canEdit"
          color="primary"
          variant="flat"
          :disabled="busy || !touched"
          @click="save"
        >
          Save this order
        </v-btn>
      </v-card-actions>
    </v-card>
  </v-dialog>
</template>

<style scoped>
.bs-order {
  padding-left: 1.75rem;
}
.bs-order-row {
  display: flex;
  align-items: center;
  gap: 0.25rem;
}
.bs-order-name {
  flex: 1;
  min-width: 0;
}
</style>
