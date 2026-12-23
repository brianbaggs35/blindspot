<script setup lang="ts">
import { computed } from "vue";
import type { TestDiff, UpdateCheck } from "../../api/types";
import { fieldLabel, summaryLines } from "../../methodologies";
import FieldDiff from "./FieldDiff.vue";

// Everything an update would change: a summary first, then each value before and after.
const props = defineProps<{ check: UpdateCheck }>();

const FROM: Record<string, string> = {
  bundled: "the copy shipped with Blindspot",
  folder: "the pack folder",
  upstream: "the published checklist",
};

const diff = computed(() => props.check.diff);
const lines = computed(() => summaryLines(diff.value));
const yours = computed(
  () => [...diff.value.changed, ...diff.value.removed].filter((test) => test.own_playbook).length,
);

interface Group {
  title: string;
  kind: "added" | "removed" | "changed";
  tests: TestDiff[];
}

const groups = computed<Group[]>(() => {
  const all: Group[] = [
    { title: "Tests changed", kind: "changed", tests: diff.value.changed },
    { title: "Tests added", kind: "added", tests: diff.value.added },
    { title: "Tests removed", kind: "removed", tests: diff.value.removed },
  ];
  return all.filter((group) => group.tests.length > 0);
});

const categories = computed(() =>
  [
    { title: "Categories added", list: diff.value.categories_added },
    { title: "Categories removed", list: diff.value.categories_removed },
  ].filter((group) => group.list.length > 0),
);

const orders = computed(() =>
  diff.value.category_order
    ? [diff.value.category_order, ...diff.value.test_order]
    : diff.value.test_order,
);
</script>

<template>
  <div>
    <dl class="bs-versions text-body-2 mb-3">
      <dt>In use</dt>
      <dd>
        Version {{ check.current_number }}, {{ check.current_label }},
        {{ check.current_tests }} tests, from
        {{ FROM[check.current_source] ?? check.current_source }}
      </dd>
      <dt>Update</dt>
      <dd>
        Version {{ check.current_number + 1 }}, {{ check.candidate_label }},
        {{ check.candidate_tests }} tests, read from {{ check.location }}
      </dd>
    </dl>

    <v-alert v-if="check.restores !== null" type="warning" variant="tonal" class="mb-3">
      This says the same as version {{ check.restores }}. Applying it goes back to that version.
    </v-alert>
    <v-alert v-else-if="check.older" type="warning" variant="tonal" class="mb-3">
      This is dated before the version in use. Applying it may undo newer changes.
    </v-alert>

    <h3 class="text-subtitle-1">What applying it does</h3>
    <ul class="ps-6 text-body-2 mb-3">
      <li v-for="line in lines" :key="line">{{ line }}</li>
      <li>Playbooks you wrote stay as you wrote them ({{ yours }} of the tests above).</li>
      <li>
        The old version is kept, and pentests already created ({{ check.pentests }}) keep the one
        they started with.
      </li>
    </ul>

    <section v-if="diff.details.length > 0" aria-label="Details">
      <h3 class="text-subtitle-1 mb-2">Details</h3>
      <FieldDiff v-for="one in diff.details" :key="one.field" :change="one" kind="changed" />
    </section>

    <section v-for="group in categories" :key="group.title" class="mb-3">
      <h3 class="text-subtitle-1">{{ group.title }} ({{ group.list.length }})</h3>
      <ul class="ps-6 text-body-2">
        <li v-for="one in group.list" :key="one.id">
          {{ one.id }} {{ one.name }} ({{ one.tests }} tests)
        </li>
      </ul>
    </section>

    <section v-if="diff.categories_changed.length > 0" aria-label="Categories changed">
      <h3 class="text-subtitle-1 mb-2">Categories changed</h3>
      <template v-for="category in diff.categories_changed" :key="category.id">
        <p class="text-body-2 font-weight-medium">{{ category.id }}</p>
        <FieldDiff v-for="one in category.changes" :key="one.field" :change="one" kind="changed" />
      </template>
    </section>

    <section v-if="orders.length > 0" aria-label="Order">
      <h3 class="text-subtitle-1 mb-1">Order</h3>
      <p class="text-body-2 mb-2">
        If you set your own execution order, it stays; this is the checklist's order underneath it.
      </p>
      <FieldDiff v-for="one in orders" :key="one.field" :change="one" kind="changed" />
    </section>

    <section v-for="group in groups" :key="group.title" class="mb-3">
      <h3 class="text-subtitle-1 mb-1">{{ group.title }} ({{ group.tests.length }})</h3>
      <v-expansion-panels multiple variant="accordion">
        <v-expansion-panel v-for="test in group.tests" :key="test.id" :value="test.id">
          <v-expansion-panel-title>
            <span>
              {{ test.id }} {{ test.name }}
              <span v-if="group.kind === 'changed'" class="d-block text-caption">
                {{ test.changes.map((one) => fieldLabel(one.field)).join(", ") }}
              </span>
            </span>
          </v-expansion-panel-title>
          <v-expansion-panel-text>
            <v-alert v-if="test.own_playbook" type="info" variant="tonal" class="mb-3">
              You wrote this test's playbook. Yours stays in use, so the playbook changes here have
              no effect.
            </v-alert>
            <FieldDiff
              v-for="one in test.changes"
              :key="one.field"
              :change="one"
              :kind="group.kind"
            />
          </v-expansion-panel-text>
        </v-expansion-panel>
      </v-expansion-panels>
    </section>
  </div>
</template>

<style scoped>
.bs-versions {
  display: grid;
  grid-template-columns: max-content 1fr;
  gap: 0.25rem 1rem;
}
.bs-versions dd {
  min-width: 0;
  overflow-wrap: anywhere;
}
</style>
