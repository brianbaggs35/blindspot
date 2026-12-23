import type {
  PlaybookSource,
  RiskClass,
  SpecDiff,
  TestDiff,
  TestSummary,
  OrderedCategory,
} from "./api/types";

export const RISKS: Record<RiskClass, { label: string; hint: string; color: string }> = {
  safe: {
    label: "Safe",
    hint: "Only observes: reads pages, headers and public sources.",
    color: "success",
  },
  active: {
    label: "Active",
    hint: "Sends requests the application was not built to expect.",
    color: "warning",
  },
  intrusive: {
    label: "Intrusive",
    hint: "Can change data or disturb the service. Always asks first.",
    color: "error",
  },
};

export const SOURCES: Record<PlaybookSource, { label: string; hint: string }> = {
  generated: { label: "Generated", hint: "Built from the category's template and the test." },
  authored: { label: "Hand-written", hint: "Written by hand for this test." },
  custom: { label: "Changed here", hint: "An administrator replaced the playbook." },
};

/** Lines of a text box as a list: one entry per line, blanks dropped. */
export function lines(text: string): string[] {
  return text
    .split("\n")
    .map((line) => line.trim())
    .filter((line) => line !== "");
}

/** A list as the lines of a text box. */
export function joinLines(items: string[]): string {
  return items.join("\n");
}

export interface Filter {
  text: string;
  risks: RiskClass[];
}

/** The tests that match what was typed (in the id, the name or a tool) and the risks chosen. */
export function matching(tests: TestSummary[], filter: Filter): TestSummary[] {
  const needle = filter.text.trim().toLowerCase();
  return tests.filter(
    (test) =>
      (filter.risks.length === 0 || filter.risks.includes(test.risk_class)) &&
      (needle === "" ||
        test.id.toLowerCase().includes(needle) ||
        test.name.toLowerCase().includes(needle) ||
        test.tools.some((tool) => tool.includes(needle))),
  );
}

const FIELD_LABELS: Record<string, string> = {
  name: "Name",
  version: "Version",
  source_url: "Source address",
  license: "Licence",
  upstream_url: "Update address",
  reporting_label: "Name in reports",
  reference: "Guide link",
  objectives: "Objectives",
  tags: "Tags",
  risk_class: "Risk",
  requires: "Only when the target has",
  approach: "Approach",
  playbook_source: "Playbook written",
  categories: "Order of categories",
  "playbook.summary": "Summary",
  "playbook.instructions": "Instructions to the agent",
  "playbook.tools": "Tools, in order",
  "playbook.manual_review": "A person reviews the result",
  "playbook.safe_steps": "Safe steps",
  "playbook.active_steps": "Active steps",
  "playbook.intrusive_steps": "Intrusive steps",
  "playbook.evidence": "Evidence to bring back",
  "playbook.success": "Passed when",
  "playbook.failure": "A finding when",
  "playbook.not_applicable": "Not applicable when",
};

/** What a compared field is called on screen. A category's order is named by its id. */
export function fieldLabel(field: string): string {
  // eslint-disable-next-line security/detect-object-injection -- a field name from our own API
  return FIELD_LABELS[field] ?? `Order of tests in ${field}`;
}

function counted(count: number, one: string, many: string): string {
  return `${String(count)} ${count === 1 ? one : many}`;
}

/** "tools (3), objectives (1)": how many changed tests each field changes in. */
function byField(tests: TestDiff[]): string {
  const counts = new Map<string, number>();
  for (const change of tests.flatMap((test) => test.changes)) {
    counts.set(change.field, (counts.get(change.field) ?? 0) + 1);
  }
  return [...counts].map(([field, count]) => `${fieldLabel(field)} (${String(count)})`).join(", ");
}

/** What an update does, a line for each kind of change. */
export function summaryLines(diff: SpecDiff): string[] {
  const tests = (list: TestDiff[]) => counted(list.length, "test", "tests");
  const categories = (list: unknown[]) => counted(list.length, "category", "categories");
  const orders = diff.test_order.length;
  return [
    diff.added.length ? `${tests(diff.added)} added` : "",
    diff.removed.length ? `${tests(diff.removed)} removed` : "",
    diff.changed.length ? `${tests(diff.changed)} changed: ${byField(diff.changed)}` : "",
    diff.categories_added.length ? `${categories(diff.categories_added)} added` : "",
    diff.categories_removed.length ? `${categories(diff.categories_removed)} removed` : "",
    diff.categories_changed.length ? `${categories(diff.categories_changed)} renamed` : "",
    diff.category_order ? "The categories change order" : "",
    orders ? `Tests change order in ${counted(orders, "category", "categories")}` : "",
    diff.details.length
      ? `Details changed: ${diff.details.map((one) => fieldLabel(one.field)).join(", ")}`
      : "",
  ].filter((line) => line !== "");
}

/** One line of a list on one side of a change, marked when the other side does not have it. */
export interface MarkedItem {
  text: string;
  marked: boolean;
}

export function markedItems(items: string[], other: string[]): MarkedItem[] {
  return items.map((text) => ({ text, marked: !other.includes(text) }));
}

/** A copy of the list with the item at `at` moved `by` places. */
export function moved<T>(items: T[], at: number, by: number): T[] {
  const next = [...items];
  next.splice(at + by, 0, ...next.splice(at, 1));
  return next;
}

/** What the order endpoint takes for the categories as they are listed. */
export function orderBody(categories: OrderedCategory[]) {
  return {
    categories: categories.map((one) => one.id),
    tests: Object.fromEntries(categories.map((one) => [one.id, one.tests.map((test) => test.id)])),
  };
}
