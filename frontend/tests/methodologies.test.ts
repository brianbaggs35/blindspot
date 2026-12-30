import { flushPromises, type VueWrapper } from "@vue/test-utils";
import { describe, expect, it, vi } from "vitest";
import { VDialog } from "vuetify/components";
import type {
  ExecutionOrder,
  FieldChange,
  Methodology,
  MethodologyDetail,
  Playbook,
  SpecDiff,
  TestDetail,
  TestDiff,
  TestSummary,
  PlannedTool,
  ToolSummary,
  UpdateCheck,
} from "../src/api/types";
import StateView from "../src/components/StateView.vue";
import {
  fieldLabel,
  joinLines,
  lines,
  markedItems,
  matching,
  moved,
  orderBody,
  summaryLines,
} from "../src/methodologies";
import MethodologiesView from "../src/views/MethodologiesView.vue";
import OrderDialog from "../src/views/methodologies/OrderDialog.vue";
import PlaybookDialog from "../src/views/methodologies/PlaybookDialog.vue";
import TestDialog from "../src/views/methodologies/TestDialog.vue";
import ToolPicker from "../src/views/methodologies/ToolPicker.vue";
import UpdateDiff from "../src/views/methodologies/UpdateDiff.vue";
import UpdatesDialog from "../src/views/methodologies/UpdatesDialog.vue";
import { dialogButton, dialogName, held, mockApi, mountWithApp, viewer } from "./helpers";

type Handlers = Parameters<typeof mockApi>[0];

const wstg: Methodology = {
  id: "wstg",
  name: "OWASP Web Security Testing Guide",
  source_url: "https://owasp.org/www-project-web-security-testing-guide/",
  license: "CC BY-SA 4.0",
  origin: "bundled",
  enabled: true,
  version_number: 1,
  version_label: "snapshot 2026-11-23",
  content_hash: "a".repeat(64),
  categories: 2,
  tests: 3,
  authored_playbooks: 1,
  custom_playbooks: 0,
  manual_review_tests: 1,
  imported_at: "2026-11-23T10:00:00Z",
  can_update_from_upstream: true,
};

const house: Methodology = {
  ...wstg,
  id: "house",
  name: "House checks",
  origin: "folder",
  can_update_from_upstream: false,
  custom_playbooks: 2,
  version_label: "2.0",
  version_number: 3,
  tests: 1,
  categories: 1,
};

function summary(changes: Partial<TestSummary>): TestSummary {
  return {
    id: "WSTG-INFO-01",
    name: "Search engine discovery",
    reference: null,
    risk_class: "safe",
    tags: [],
    requires: [],
    tools: ["b.http"],
    manual_review: false,
    playbook_source: "generated",
    ...changes,
  };
}

const detail: MethodologyDetail = {
  ...wstg,
  category_list: [
    {
      id: "WSTG-INFO",
      name: "Information Gathering",
      reporting_label: null,
      tests: [
        summary({}),
        summary({
          id: "WSTG-INFO-02",
          name: "Fingerprint the web server",
          risk_class: "active",
          tools: ["c.nmap"],
          playbook_source: "authored",
        }),
      ],
    },
    {
      id: "WSTG-ATHN",
      name: "Authentication",
      reporting_label: null,
      tests: [
        summary({
          id: "WSTG-ATHN-01",
          name: "Credentials over an encrypted channel",
          risk_class: "intrusive",
          tools: [],
          manual_review: true,
          playbook_source: "custom",
        }),
      ],
    },
  ],
};

const houseDetail: MethodologyDetail = {
  ...house,
  category_list: [
    {
      id: "HOUSE-ONE",
      name: "House rules",
      reporting_label: null,
      tests: [summary({ id: "HOUSE-ONE-01", name: "Check the banner" })],
    },
  ],
};

const playbook: Playbook = {
  summary: "Check search engine discovery",
  instructions: "Look at what search engines know.",
  tools: ["b.http"],
  manual_review: false,
  safe_steps: ["Search for the site"],
  active_steps: ["Request robots.txt"],
  intrusive_steps: ["Ask first"],
  evidence: ["The result page"],
  success: "Nothing sensitive is indexed.",
  failure: "Sensitive pages are indexed.",
  not_applicable: ["The site is private"],
};

function testDetail(changes: Partial<TestDetail["test"]> = {}): TestDetail {
  return {
    methodology_id: "wstg",
    category_id: "WSTG-INFO",
    category_name: "Information Gathering",
    test: {
      id: "WSTG-INFO-01",
      name: "Search engine discovery",
      reference: "https://owasp.org/test",
      objectives: ["Find indexed pages"],
      tags: [],
      risk_class: "safe",
      requires: [],
      approach: null,
      playbook,
      playbook_source: "generated",
      ...changes,
    },
  };
}

const noDiff: SpecDiff = {
  details: [],
  categories_added: [],
  categories_removed: [],
  categories_changed: [],
  added: [],
  removed: [],
  changed: [],
  category_order: null,
  test_order: [],
};

function testDiff(id: string, changes: FieldChange[], own = false): TestDiff {
  return { id, name: `Test ${id}`, category: "WSTG-INFO", changes, own_playbook: own };
}

const fullDiff: SpecDiff = {
  details: [{ field: "license", before: "CC BY-SA 4.0", after: "CC0" }],
  categories_added: [{ id: "WSTG-NEW", name: "New things", tests: 2 }],
  categories_removed: [{ id: "WSTG-OLD", name: "Old things", tests: 1 }],
  categories_changed: [
    {
      id: "WSTG-INFO",
      name: "Recon",
      changes: [{ field: "name", before: "Information Gathering", after: "Recon" }],
    },
  ],
  added: [testDiff("WSTG-INFO-99", [{ field: "name", before: null, after: "A new test" }])],
  removed: [
    testDiff("WSTG-INFO-98", [
      { field: "name", before: "An old test", after: null },
      { field: "playbook.tools", before: ["c.nmap"], after: null },
    ]),
  ],
  changed: [
    testDiff(
      "WSTG-INFO-02",
      [
        { field: "playbook.tools", before: ["p.zap", "b.http"], after: ["o.zap", "b.http"] },
        { field: "approach", before: null, after: "Look closely" },
        { field: "objectives", before: ["Find it"], after: [] },
      ],
      true,
    ),
  ],
  category_order: {
    field: "categories",
    before: ["WSTG-INFO", "WSTG-CONF"],
    after: ["WSTG-CONF", "WSTG-INFO"],
  },
  test_order: [{ field: "WSTG-INFO", before: ["a", "b"], after: ["b", "a"] }],
};

function update(changes: Partial<UpdateCheck> = {}): UpdateCheck {
  return {
    source: "origin",
    location: "the copy that ships with this release",
    current_hash: "a".repeat(64),
    current_label: "snapshot 2026-11-23",
    current_number: 1,
    current_source: "bundled",
    current_tests: 133,
    candidate_hash: "b".repeat(64),
    candidate_label: "snapshot 2026-12-01",
    candidate_tests: 134,
    changed: true,
    restores: null,
    older: false,
    pentests: 3,
    diff: fullDiff,
    ...changes,
  };
}

const registry: ToolSummary[] = [
  { id: "b.http", name: "Web request", risk: "passive", explain: "Asks for a page." },
  { id: "c.nmap", name: "Nmap", risk: "active", explain: "Looks for ports." },
  { id: "o.zap", name: "OWASP ZAP", risk: "intrusive", explain: "Scans." },
];
const planned: PlannedTool[] = [
  {
    id: "p.osint",
    name: "theHarvester",
    explain: "Collects names from public sources.",
    reason: "Blindspot does not yet run it.",
  },
];
const TOOLS_HANDLER: Handlers = {
  "GET /api/tools": { json: registry },
  "GET /api/tools/planned": { json: planned },
};

interface PendingAnswer {
  resolve: (response: Response) => void;
  reject: (error: Error) => void;
}

/** `fetch` that holds back every answer but the tool lists, to choose the order they arrive in. */
function holdingBack(waiting: PendingAnswer[]) {
  vi.stubGlobal(
    "fetch",
    vi.fn((input: string) =>
      input.startsWith("/api/tools")
        ? Promise.resolve(new Response("[]", { headers: { "Content-Type": "application/json" } }))
        : new Promise<Response>((resolve, reject) => {
            waiting.push({ resolve, reject });
          }),
    ),
  );
}

function handlers(extra: Handlers = {}, list: Methodology[] = [wstg]): Handlers {
  return {
    "GET /api/methodologies": { json: list },
    "GET /api/methodologies/wstg": { json: detail },
    "GET /api/methodologies/house": { json: houseDetail },
    ...extra,
  };
}

async function page(extra: Handlers = {}, list: Methodology[] = [wstg]) {
  const api = mockApi(handlers(extra, list));
  const mounted = await mountWithApp(MethodologiesView, "/methodologies");
  await flushPromises();
  return { ...api, ...mounted };
}

type Wrapper = Awaited<ReturnType<typeof page>>["wrapper"];

function button(wrapper: Wrapper | VueWrapper, label: string) {
  return wrapper.findAll("button").find((one) => one.text() === label);
}

async function click(wrapper: Wrapper, label: string) {
  await button(wrapper, label)?.trigger("click");
  await flushPromises();
}

async function press(label: string) {
  dialogButton(label)?.click();
  await flushPromises();
}

function field(wrapper: Wrapper | VueWrapper, label: string) {
  return wrapper
    .findAllComponents({ name: "VTextField" })
    .find((one) => one.props("label") === label);
}

// Emits an event as a component would, for the components found by name (which are untyped).
function emitFrom(found: { vm: unknown }, event: string, ...args: unknown[]) {
  (found.vm as { $emit: (name: string, ...rest: unknown[]) => void }).$emit(event, ...args);
}

function alertText() {
  return Array.from(document.body.querySelectorAll(".v-dialog .v-alert[role=alert]"))
    .map((one) => one.textContent)
    .join(" ");
}

async function openCategories(wrapper: Wrapper) {
  for (const title of wrapper.findAll(".v-expansion-panel-title")) {
    if (title.attributes("aria-expanded") !== "true") await title.trigger("click");
  }
  await flushPromises();
}

async function openTest(wrapper: Wrapper, id: string) {
  await openCategories(wrapper);
  await wrapper.get(`[aria-label^='${id}']`).trigger("click");
  await flushPromises();
}

describe("methodology helpers", () => {
  it("turns a text box into a list and back", () => {
    expect(lines(" one \n\n  \ntwo\n")).toEqual(["one", "two"]);
    expect(lines("")).toEqual([]);
    expect(joinLines(["a", "b"])).toBe("a\nb");
  });

  it("filters tests by what was typed and by risk", () => {
    const tests = detail.category_list.flatMap((category) => category.tests);
    expect(matching(tests, { text: "", risks: [] })).toHaveLength(3);
    expect(matching(tests, { text: "  ", risks: [] })).toHaveLength(3);
    expect(matching(tests, { text: "athn-01", risks: [] }).map((one) => one.id)).toEqual([
      "WSTG-ATHN-01",
    ]);
    expect(matching(tests, { text: "FINGERPRINT", risks: [] }).map((one) => one.id)).toEqual([
      "WSTG-INFO-02",
    ]);
    expect(matching(tests, { text: "nmap", risks: [] }).map((one) => one.id)).toEqual([
      "WSTG-INFO-02",
    ]);
    expect(matching(tests, { text: "", risks: ["safe", "intrusive"] })).toHaveLength(2);
    expect(matching(tests, { text: "nmap", risks: ["safe"] })).toEqual([]);
  });

  it("sums an update up in a line for each kind of change", () => {
    expect(summaryLines(noDiff)).toEqual([]);
    expect(summaryLines(fullDiff)).toEqual([
      "1 test added",
      "1 test removed",
      "1 test changed: Tools, in order (1), Approach (1), Objectives (1)",
      "1 category added",
      "1 category removed",
      "1 category renamed",
      "The categories change order",
      "Tests change order in 1 category",
      "Details changed: Licence",
    ]);
    const two = { ...noDiff, added: [...fullDiff.added, ...fullDiff.added] };
    expect(summaryLines(two)).toEqual(["2 tests added"]);
  });

  it("names fields in words and marks what only one side has", () => {
    expect(fieldLabel("playbook.success")).toBe("Passed when");
    expect(fieldLabel("WSTG-INFO")).toBe("Order of tests in WSTG-INFO");
    expect(markedItems(["a", "b"], ["b"])).toEqual([
      { text: "a", marked: true },
      { text: "b", marked: false },
    ]);
  });
});

describe("MethodologiesView", () => {
  it("lists the categories and tests with what each one is", async () => {
    const { wrapper } = await page();
    expect(wrapper.get("h1").text()).toBe("Methodologies");
    const text = wrapper.text();
    expect(text).toContain("OWASP Web Security Testing Guide");
    expect(text).toContain("2 categories");
    expect(text).toContain("3 tests");
    expect(text).toContain("1 hand-written playbooks");
    expect(text).toContain("1 reviewed by a person");
    expect(text).toContain("snapshot 2026-11-23 (version 1)");
    expect(text).toContain("Licence: CC BY-SA 4.0");
    expect(text).not.toContain("changed here");
    expect(text).toContain("Showing 3 of 3 tests.");
    expect(text).toContain("Information Gathering");
    expect(text).toContain("Authentication");
    expect(wrapper.find(".v-tab").exists()).toBe(false);
    expect(wrapper.get("a[rel='noopener noreferrer']").attributes("href")).toBe(wstg.source_url);
  });

  it("shows the tests of a category with their risk and where the playbook came from", async () => {
    const { wrapper } = await page();
    await openCategories(wrapper);
    const text = wrapper.text();
    expect(text).toContain("Search engine discovery");
    expect(text).toContain("Safe");
    expect(text).toContain("Active");
    expect(text).toContain("Intrusive");
    expect(text).toContain("Hand-written");
    expect(text).toContain("Changed here");
    expect(text).not.toContain("Generated");
  });

  it("has a tab for each methodology and loads the one chosen", async () => {
    const { wrapper, calls } = await page({}, [wstg, house]);
    const tabs = wrapper.findAll(".v-tab");
    expect(tabs.map((one) => one.text())).toEqual([wstg.name, house.name]);
    await tabs[1]?.trigger("click");
    await flushPromises();
    expect(calls.some((call) => call.key === "GET /api/methodologies/house")).toBe(true);
    expect(wrapper.text()).toContain("2 changed here");
    expect(wrapper.text()).toContain("Showing 1 of 1 tests.");
  });

  it("narrows the tests by search and by risk, and says when none match", async () => {
    const { wrapper } = await page();
    await field(wrapper, "Search tests, ids and tools")?.setValue("nmap");
    expect(wrapper.text()).toContain("Showing 1 of 3 tests.");
    expect(wrapper.text()).not.toContain("Authentication");
    await field(wrapper, "Search tests, ids and tools")?.setValue("");
    const chips = wrapper.findAll(".v-btn-toggle .v-btn");
    expect(chips.map((one) => one.text())).toEqual(["Safe", "Active", "Intrusive"]);
    await chips[2]?.trigger("click");
    expect(wrapper.text()).toContain("Showing 1 of 3 tests.");
    await field(wrapper, "Search tests, ids and tools")?.setValue("nothing like this");
    expect(wrapper.text()).toContain("No test matches that search.");
    expect(wrapper.text()).not.toContain("Showing");
  });

  it("gives an administrator the controls and a viewer none", async () => {
    const { wrapper } = await page();
    expect(button(wrapper, "Read packs folder")).toBeDefined();
    expect(button(wrapper, "Check for updates")).toBeDefined();
    expect(wrapper.findComponent({ name: "VSwitch" }).exists()).toBe(true);
    mockApi(handlers());
    const other = await mountWithApp(MethodologiesView, "/methodologies", {}, { user: viewer });
    await flushPromises();
    expect(button(other.wrapper, "Read packs folder")).toBeUndefined();
    expect(button(other.wrapper, "Check for updates")).toBeUndefined();
    expect(other.wrapper.findComponent({ name: "VSwitch" }).exists()).toBe(false);
    expect(other.wrapper.text()).toContain("Information Gathering");
  });

  it("explains an empty list", async () => {
    const { wrapper } = await page({}, []);
    expect(wrapper.text()).toContain("No methodologies");
    expect(wrapper.text()).toContain("None is installed.");
    expect(button(wrapper, "Check for updates")?.attributes("disabled")).toBeDefined();
  });

  it("explains a failure and tries again", async () => {
    mockApi(handlers({ "GET /api/methodologies": { status: 500, json: { title: "Down" } } }));
    const { wrapper } = await mountWithApp(MethodologiesView, "/methodologies");
    await flushPromises();
    expect(wrapper.text()).toContain("Could not load the methodologies");
    expect(wrapper.text()).toContain("Down");
    mockApi(handlers());
    wrapper.getComponent(StateView).vm.$emit("action");
    await flushPromises();
    expect(wrapper.text()).toContain("Information Gathering");
  });

  it("drops a load that arrives after a newer one", async () => {
    const waiting: { path: string; resolve: (response: Response) => void }[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(
        (input: RequestInfo | URL) =>
          new Promise<Response>((resolve) => {
            waiting.push({ path: input as string, resolve });
          }),
      ),
    );
    const { wrapper } = await mountWithApp(MethodologiesView, "/methodologies");
    wrapper.getComponent(StateView).vm.$emit("action");
    await flushPromises();
    const answer = async (path: string, index: number, json: unknown) => {
      waiting
        .filter((one) => one.path === path)
        .at(index)
        ?.resolve(
          new Response(JSON.stringify(json), { headers: { "Content-Type": "application/json" } }),
        );
      await flushPromises();
    };
    await answer("/api/methodologies", 1, [wstg]);
    await answer("/api/methodologies/wstg", 0, detail);
    await answer("/api/methodologies", 0, [wstg, house]);
    await answer("/api/methodologies/wstg", 1, houseDetail);
    expect(wrapper.text()).toContain("Information Gathering");
    expect(wrapper.text()).not.toContain("House rules");
  });

  it("ignores a failure that arrives after a newer load", async () => {
    const pending: { resolve: (value: Response) => void; reject: (error: Error) => void }[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(
        (input: RequestInfo | URL) =>
          new Promise<Response>((resolve, reject) => {
            if (input === "/api/methodologies") pending.push({ resolve, reject });
            else {
              resolve(
                new Response(JSON.stringify(detail), {
                  headers: { "Content-Type": "application/json" },
                }),
              );
            }
          }),
      ),
    );
    const { wrapper } = await mountWithApp(MethodologiesView, "/methodologies");
    wrapper.getComponent(StateView).vm.$emit("action");
    await flushPromises();
    pending[1]?.resolve(
      new Response(JSON.stringify([wstg]), { headers: { "Content-Type": "application/json" } }),
    );
    await flushPromises();
    pending[0]?.reject(new Error("late failure"));
    await flushPromises();
    expect(wrapper.text()).not.toContain("Could not load the methodologies");
  });

  it("turns a methodology on and off", async () => {
    const { wrapper, calls } = await page({
      "PATCH /api/methodologies/wstg": { json: { ...wstg, enabled: false } },
    });
    emitFrom(wrapper.getComponent({ name: "VSwitch" }), "update:modelValue", false);
    await flushPromises();
    expect(calls.find((call) => call.key === "PATCH /api/methodologies/wstg")?.body).toEqual({
      enabled: false,
    });
    expect(document.body.textContent).toContain("OWASP Web Security Testing Guide is off.");
    emitFrom(wrapper.getComponent({ name: "VSwitch" }), "update:modelValue", true);
    await flushPromises();
    expect(calls.filter((call) => call.key === "PATCH /api/methodologies/wstg")).toHaveLength(2);
    expect(document.body.textContent).toContain("OWASP Web Security Testing Guide is on.");
  });

  it("treats a cleared switch as off", async () => {
    const { wrapper, calls } = await page({ "PATCH /api/methodologies/wstg": { json: wstg } });
    emitFrom(wrapper.getComponent({ name: "VSwitch" }), "update:modelValue", null);
    await flushPromises();
    expect(calls.find((call) => call.key === "PATCH /api/methodologies/wstg")?.body).toEqual({
      enabled: false,
    });
  });

  it("says why a switch could not be changed", async () => {
    const { wrapper } = await page({
      "PATCH /api/methodologies/wstg": { status: 500, json: { title: "Nope" } },
    });
    emitFrom(wrapper.getComponent({ name: "VSwitch" }), "update:modelValue", false);
    await flushPromises();
    expect(document.body.textContent).toContain("Nope");
  });

  it("reads the packs folder and reports what it found", async () => {
    const { wrapper } = await page({
      "POST /api/methodologies/reload": {
        json: {
          added: ["house"],
          updates_available: ["wstg"],
          problems: { broken: "There is no tools.yaml" },
        },
      },
    });
    await click(wrapper, "Read packs folder");
    const text = document.body.textContent;
    expect(text).toContain("Added house.");
    expect(text).toContain("Updates are waiting for wstg.");
    expect(text).toContain("broken: There is no tools.yaml");
  });

  it("says when the folder has nothing new", async () => {
    const { wrapper } = await page({
      "POST /api/methodologies/reload": {
        json: { added: [], updates_available: [], problems: {} },
      },
    });
    await click(wrapper, "Read packs folder");
    expect(document.body.textContent).toContain("No new packs.");
  });

  it("says why the folder could not be read", async () => {
    const { wrapper } = await page({
      "POST /api/methodologies/reload": { status: 500, json: { title: "Disk trouble" } },
    });
    await click(wrapper, "Read packs folder");
    expect(document.body.textContent).toContain("Disk trouble");
  });

  it("opens a test, and shows its playbook", async () => {
    const { wrapper } = await page({
      "GET /api/methodologies/wstg/tests/WSTG-INFO-01": { json: testDetail() },
    });
    await openTest(wrapper, "WSTG-INFO-01");
    const dialog = wrapper.getComponent(TestDialog);
    expect(dialog.props("testId")).toBe("WSTG-INFO-01");
    const text = document.body.textContent;
    expect(text).toContain("WSTG-INFO-01 · Search engine discovery");
    expect(dialogName()).toBe("WSTG-INFO-01 · Search engine discovery");
    expect(text).toContain("Look at what search engines know.");
    expect(text).toContain("Request robots.txt");
  });

  it("refreshes the list after a playbook was changed in a test", async () => {
    const { wrapper, calls } = await page({
      "GET /api/methodologies/wstg/tests/WSTG-INFO-01": { json: testDetail() },
    });
    await openTest(wrapper, "WSTG-INFO-01");
    const before = calls.filter((call) => call.key === "GET /api/methodologies").length;
    wrapper.getComponent(TestDialog).vm.$emit("changed");
    await flushPromises();
    expect(calls.filter((call) => call.key === "GET /api/methodologies")).toHaveLength(before + 1);
  });

  it("applies an update from the dialog and says which version is now in use", async () => {
    const { wrapper } = await page({
      "GET /api/methodologies/wstg/updates?source=origin": { json: update() },
      "POST /api/methodologies/wstg/updates": {
        json: { ...wstg, version_number: 2, version_label: "snapshot 2026-12-01" },
      },
    });
    await click(wrapper, "Check for updates");
    await press("Check for an update");
    await press("Apply this update");
    expect(document.body.textContent).toContain(
      "OWASP Web Security Testing Guide is now snapshot 2026-12-01.",
    );
    expect(wrapper.getComponent(UpdatesDialog).props("modelValue")).toBe(false);
  });
});

describe("the parts of the page that need no data", () => {
  it("has nothing to list, switch or change without a methodology", async () => {
    const { wrapper } = await page({}, []);
    const vm = wrapper.vm as unknown as {
      categories: unknown[];
      toggle: (on: boolean) => Promise<void>;
    };
    expect(vm.categories).toEqual([]);
    await vm.toggle(true);
    expect(document.body.textContent).not.toContain(" is on.");
  });

  it("follows its dialogs when they close themselves", async () => {
    const { wrapper } = await page({
      "GET /api/methodologies/wstg/tests/WSTG-INFO-01": { json: testDetail() },
    });
    await openTest(wrapper, "WSTG-INFO-01");
    wrapper.getComponent(TestDialog).vm.$emit("update:modelValue", false);
    wrapper.getComponent(UpdatesDialog).vm.$emit("update:modelValue", true);
    await flushPromises();
    expect(wrapper.getComponent(TestDialog).props("modelValue")).toBe(false);
    expect(wrapper.getComponent(UpdatesDialog).props("modelValue")).toBe(true);
    wrapper.getComponent(UpdatesDialog).vm.$emit("update:modelValue", false);
    await flushPromises();
    expect(wrapper.getComponent(UpdatesDialog).props("modelValue")).toBe(false);
  });

  it("lets the notice close itself", async () => {
    const { wrapper } = await page({
      "POST /api/methodologies/reload": {
        json: { added: [], updates_available: [], problems: {} },
      },
    });
    await click(wrapper, "Read packs folder");
    emitFrom(wrapper.getComponent({ name: "VSnackbar" }), "update:modelValue", false);
    await flushPromises();
    expect(wrapper.getComponent({ name: "VSnackbar" }).props("modelValue")).toBe(false);
  });

  it("lets each dialog close itself", async () => {
    mockApi({
      "GET /api/methodologies/wstg/tests/WSTG-INFO-01": { json: testDetail() },
      "GET /api/methodologies/wstg/updates?source=origin": { json: update() },
    });
    for (const [component, props] of [
      [TestDialog, { methodologyId: "wstg", testId: "WSTG-INFO-01", canEdit: true }],
      [PlaybookDialog, { methodologyId: "wstg", testId: "WSTG-INFO-01", playbook }],
      [UpdatesDialog, { methodology: wstg }],
    ] as const) {
      const { wrapper } = await mountWithApp(component, "/methodologies", {
        modelValue: true,
        ...props,
      });
      await flushPromises();
      emitFrom(wrapper.getComponent({ name: "VDialog" }), "update:modelValue", false);
      await flushPromises();
      expect(wrapper.emitted("update:modelValue")?.at(-1)).toEqual([false]);
    }
  });

  it("has no steps or parts to list before there is anything to show", async () => {
    mockApi({});
    const test = await mountWithApp(TestDialog, "/methodologies", {
      modelValue: false,
      methodologyId: "wstg",
      testId: "WSTG-INFO-01",
      canEdit: false,
    });
    const updates = await mountWithApp(UpdatesDialog, "/methodologies", {
      modelValue: false,
      methodology: wstg,
    });
    expect((test.wrapper.vm as unknown as { steps: unknown[] }).steps).toEqual([]);
    expect(updates.wrapper.findComponent(UpdateDiff).exists()).toBe(false);
  });
});

describe("TestDialog", () => {
  async function dialog(
    changes: Partial<TestDetail["test"]> = {},
    canEdit = true,
    extra: Handlers = {},
  ) {
    const api = mockApi({
      ...TOOLS_HANDLER,
      "GET /api/methodologies/wstg/tests/WSTG-INFO-01": { json: testDetail(changes) },
      ...extra,
    });
    const mounted = await mountWithApp(TestDialog, "/methodologies", {
      modelValue: false,
      methodologyId: "wstg",
      testId: "WSTG-INFO-01",
      canEdit,
    });
    await mounted.wrapper.setProps({ modelValue: true });
    await flushPromises();
    return { ...api, ...mounted };
  }

  it("names every tool, and says what a missing one is and why it is missing", async () => {
    await dialog({ playbook: { ...playbook, tools: ["b.http", "p.osint", "x.gone"] } });
    const items = [...document.body.querySelectorAll(".v-dialog li")].map((one) =>
      one.textContent.replace(/\s+/g, " ").trim(),
    );
    expect(items).toContain("Web request (b.http) Asks for a page.");
    expect(items).toContain(
      "theHarvester (p.osint) Not available Collects names from public sources.Blindspot does not yet run it.",
    );
    expect(items).toContain("x.gone Not available");
  });

  it("shows everything the agent is told", async () => {
    await dialog({ requires: ["saml"] });
    const text = document.body.textContent;
    for (const expected of [
      "Search engine discovery",
      "Information Gathering",
      "only if the target has saml",
      "Find indexed pages",
      "Check search engine discovery",
      "Look at what search engines know.",
      "Safe steps",
      "Search for the site",
      "Active steps",
      "Intrusive steps, only after approval",
      "The result page",
      "Nothing sensitive is indexed.",
      "Sensitive pages are indexed.",
      "Not applicable when",
      "The site is private",
      "Generated",
    ]) {
      expect(text).toContain(expected);
    }
    expect(document.body.querySelector("a[href='https://owasp.org/test']")).not.toBeNull();
    expect(text).not.toContain("A person reviews the result");
    expect(text).not.toContain("None: this test is done by the agent");
  });

  it("leaves out what a playbook does not have", async () => {
    await dialog({
      reference: null,
      playbook: {
        ...playbook,
        tools: [],
        manual_review: true,
        safe_steps: [],
        active_steps: [],
        intrusive_steps: [],
        not_applicable: [],
      },
    });
    const text = document.body.textContent;
    expect(text).toContain("A person reviews the result");
    expect(text).toContain("None: this test is done by the agent");
    expect(text).not.toContain("Safe steps");
    expect(text).not.toContain("Active steps");
    expect(text).not.toContain("Intrusive steps");
    expect(text).not.toContain("Not applicable when");
    expect(text).not.toContain("Read the test in its guide");
  });

  it("explains a failure to load", async () => {
    await dialog({}, true, {
      "GET /api/methodologies/wstg/tests/WSTG-INFO-01": { status: 404, json: { title: "Gone" } },
    });
    expect(alertText()).toContain("Gone");
    expect(document.body.textContent).toContain("Loading the test");
    expect(dialogName()).toBe("Loading the test");
    expect(dialogButton("Edit the playbook")).toBeUndefined();
  });

  it("shows a viewer the playbook without the buttons", async () => {
    await dialog({}, false);
    expect(dialogButton("Edit the playbook")).toBeUndefined();
    expect(dialogButton("Put the original back")).toBeUndefined();
    expect(dialogButton("Close")).toBeDefined();
  });

  it("closes", async () => {
    const { wrapper } = await dialog();
    await press("Close");
    expect(wrapper.emitted("update:modelValue")?.at(-1)).toEqual([false]);
  });

  it("only offers to put the original back when the playbook was changed", async () => {
    await dialog({ playbook_source: "authored" });
    expect(dialogButton("Put the original back")).toBeUndefined();
    expect(dialogButton("Edit the playbook")).toBeDefined();
  });

  it("puts the original back and reloads", async () => {
    const { wrapper, calls } = await dialog({ playbook_source: "custom" }, true, {
      "DELETE /api/methodologies/wstg/tests/WSTG-INFO-01/playbook": { status: 204 },
    });
    await press("Put the original back");
    expect(
      calls.some(
        (call) => call.key === "DELETE /api/methodologies/wstg/tests/WSTG-INFO-01/playbook",
      ),
    ).toBe(true);
    expect(wrapper.emitted("changed")).toHaveLength(1);
    expect(
      calls.filter((call) => call.key === "GET /api/methodologies/wstg/tests/WSTG-INFO-01"),
    ).toHaveLength(2);
  });

  it("says why the original could not be put back", async () => {
    const { wrapper } = await dialog({ playbook_source: "custom" }, true, {
      "DELETE /api/methodologies/wstg/tests/WSTG-INFO-01/playbook": {
        status: 500,
        json: { title: "Cannot" },
      },
    });
    await press("Put the original back");
    expect(alertText()).toContain("Cannot");
    expect(wrapper.emitted("changed")).toBeUndefined();
  });

  it("ignores a load that arrives after a newer one", async () => {
    const waiting: PendingAnswer[] = [];
    holdingBack(waiting);
    const { wrapper } = await mountWithApp(TestDialog, "/methodologies", {
      modelValue: false,
      methodologyId: "wstg",
      testId: "WSTG-INFO-01",
      canEdit: true,
    });
    await wrapper.setProps({ modelValue: true });
    await wrapper.setProps({ modelValue: false });
    await wrapper.setProps({ modelValue: true });
    await flushPromises();
    const reply = async (index: number, name: string) => {
      waiting.at(index)?.resolve(
        new Response(JSON.stringify(testDetail({ name })), {
          headers: { "Content-Type": "application/json" },
        }),
      );
      await flushPromises();
    };
    await reply(1, "The newer one");
    await reply(0, "The older one");
    expect(document.body.textContent).toContain("The newer one");
    expect(document.body.textContent).not.toContain("The older one");
  });

  it("ignores a failure that arrives after a newer load", async () => {
    const waiting: PendingAnswer[] = [];
    holdingBack(waiting);
    const { wrapper } = await mountWithApp(TestDialog, "/methodologies", {
      modelValue: false,
      methodologyId: "wstg",
      testId: "WSTG-INFO-01",
      canEdit: true,
    });
    await wrapper.setProps({ modelValue: true });
    await wrapper.setProps({ modelValue: false });
    await wrapper.setProps({ modelValue: true });
    await flushPromises();
    waiting[1]?.resolve(
      new Response(JSON.stringify(testDetail()), {
        headers: { "Content-Type": "application/json" },
      }),
    );
    await flushPromises();
    waiting[0]?.reject(new Error("late failure"));
    await flushPromises();
    expect(alertText()).not.toContain("late failure");
  });

  it("opens the editor and shows what the editor saved", async () => {
    const { wrapper } = await dialog({}, true, {
      "PUT /api/methodologies/wstg/tests/WSTG-INFO-01/playbook": {
        json: testDetail({ name: "Renamed by the server", playbook_source: "custom" }),
      },
    });
    await press("Edit the playbook");
    expect(wrapper.getComponent(PlaybookDialog).props("modelValue")).toBe(true);
    expect(dialogName()).toBe("Edit the playbook");
    await press("Save playbook");
    expect(wrapper.emitted("changed")).toHaveLength(1);
    expect(document.body.textContent).toContain("Renamed by the server");
  });
});

describe("PlaybookDialog", () => {
  async function editor(extra: Handlers = {}, from: Playbook = playbook) {
    const api = mockApi({ ...TOOLS_HANDLER, ...extra });
    const mounted = await mountWithApp(PlaybookDialog, "/methodologies", {
      modelValue: false,
      methodologyId: "wstg",
      testId: "WSTG-INFO-01",
      playbook: from,
    });
    await mounted.wrapper.setProps({ modelValue: true });
    await flushPromises();
    return { ...api, ...mounted };
  }

  async function submit() {
    document.body
      .querySelector<HTMLFormElement>(".v-dialog form")
      ?.dispatchEvent(new Event("submit", { cancelable: true }));
    await flushPromises();
  }

  function box(label: string) {
    return Array.from(document.body.querySelectorAll<HTMLElement>(".v-dialog .v-field"))
      .find((one) => one.querySelector("label")?.textContent === label)
      ?.querySelector<HTMLInputElement | HTMLTextAreaElement>("input, textarea");
  }

  it("starts from the playbook it was given", async () => {
    await editor();
    expect(box("Summary")?.value).toBe(playbook.summary);
    expect(box("Instructions to the agent")?.value).toBe(playbook.instructions);
    expect(box("Safe steps")?.value).toBe("Search for the site");
    expect(box("Mark it not applicable when")?.value).toBe("The site is private");
    expect(document.body.textContent).toContain("b.http");
  });

  it("saves what was typed, one entry to a line", async () => {
    const { wrapper, calls } = await editor({
      "PUT /api/methodologies/wstg/tests/WSTG-INFO-01/playbook": { json: testDetail() },
    });
    const typed = {
      Summary: "  A new summary ",
      "Instructions to the agent": "Do the new thing.",
      "Safe steps": "one\n\ntwo\n",
      "Active steps": "",
      "Intrusive steps (always ask first)": "ask\n",
      "Evidence to bring back": "proof",
      "Mark it passed when": " fine ",
      "Report a finding when": "bad",
      "Mark it not applicable when": "",
    };
    for (const [label, value] of Object.entries(typed)) {
      const input = box(label);
      if (input === null || input === undefined) throw new Error(`no ${label}`);
      input.value = value;
      input.dispatchEvent(new Event("input"));
    }
    emitFrom(wrapper.getComponent({ name: "VSwitch" }), "update:modelValue", true);
    wrapper.getComponent(ToolPicker).vm.$emit("update:modelValue", ["b.http", "c.nmap"]);
    await flushPromises();
    await submit();
    expect(
      calls.find((call) => call.key === "PUT /api/methodologies/wstg/tests/WSTG-INFO-01/playbook")
        ?.body,
    ).toEqual({
      summary: "A new summary",
      instructions: "Do the new thing.",
      tools: ["b.http", "c.nmap"],
      manual_review: true,
      safe_steps: ["one", "two"],
      active_steps: [],
      intrusive_steps: ["ask"],
      evidence: ["proof"],
      success: "fine",
      failure: "bad",
      not_applicable: [],
    });
    expect(wrapper.emitted("saved")).toHaveLength(1);
    expect(wrapper.emitted("update:modelValue")?.at(-1)).toEqual([false]);
  });

  function chosen() {
    return [...document.querySelectorAll(".bs-tool-name")].map((one) =>
      one.textContent.replace(/\s+/g, " ").trim(),
    );
  }

  async function choose(label: string) {
    document.querySelector<HTMLElement>(`[aria-label="${label}"]`)?.click();
    await flushPromises();
  }

  it("adds, orders and removes the tools of a test", async () => {
    const { wrapper } = await editor({}, { ...playbook, tools: ["b.http", "x.gone"] });
    expect(chosen()).toEqual(["Web request (b.http)", "x.gone Not available"]);
    const adder = wrapper.getComponent({ name: "VAutocomplete" });
    expect(adder.props("items")).toEqual([
      { value: "c.nmap", title: "Nmap (c.nmap)" },
      { value: "o.zap", title: "OWASP ZAP (o.zap)" },
    ]);
    emitFrom(adder, "update:modelValue", "c.nmap");
    emitFrom(adder, "update:modelValue", null);
    await flushPromises();
    await choose("Move c.nmap earlier");
    await choose("Move b.http later");
    expect(chosen()).toEqual(["Nmap (c.nmap)", "Web request (b.http)", "x.gone Not available"]);
    await choose("Remove x.gone");
    expect(chosen()).toEqual(["Nmap (c.nmap)", "Web request (b.http)"]);
    await choose("Remove c.nmap");
    await choose("Remove b.http");
    expect(document.body.textContent).toContain("No tool chosen.");
  });

  it("says why a tool in the list cannot be used", async () => {
    await editor({}, { ...playbook, tools: ["p.osint"] });
    expect(chosen()).toEqual([
      "theHarvester (p.osint) Not available Blindspot does not yet run it.",
    ]);
  });

  it("still lists the tools when the names of the missing ones cannot be read", async () => {
    await editor(
      { "GET /api/tools/planned": { status: 500, json: { title: "Broken" } } },
      { ...playbook, tools: ["b.http", "p.osint"] },
    );
    expect(chosen()).toEqual(["Web request (b.http)", "p.osint Not available"]);
  });

  it("says when the tools cannot be listed, and calls none of them missing", async () => {
    await editor({ "GET /api/tools": { status: 500, json: { title: "Broken" } } });
    expect(alertText()).toContain("The list of tools could not be read. Broken");
    expect(chosen()).toEqual(["b.http"]);
  });

  it("keeps the dialog open and says why a save was refused", async () => {
    const { wrapper } = await editor({
      "PUT /api/methodologies/wstg/tests/WSTG-INFO-01/playbook": {
        status: 422,
        json: { title: "Not a valid playbook" },
      },
    });
    await submit();
    expect(alertText()).toContain("Not a valid playbook");
    expect(wrapper.emitted("saved")).toBeUndefined();
    expect(wrapper.emitted("update:modelValue")).toBeUndefined();
  });

  it("starts again from the playbook each time it opens", async () => {
    const { wrapper } = await editor({
      "PUT /api/methodologies/wstg/tests/WSTG-INFO-01/playbook": {
        status: 422,
        json: { title: "Refused" },
      },
    });
    const input = box("Summary");
    if (input === null || input === undefined) throw new Error("no summary");
    input.value = "Changed";
    input.dispatchEvent(new Event("input"));
    await submit();
    expect(alertText()).toContain("Refused");
    await wrapper.setProps({ modelValue: false });
    await wrapper.setProps({ modelValue: true });
    await flushPromises();
    expect(box("Summary")?.value).toBe(playbook.summary);
    expect(alertText()).not.toContain("Refused");
  });

  it("cancels", async () => {
    const { wrapper } = await editor();
    await press("Cancel");
    expect(wrapper.emitted("update:modelValue")?.at(-1)).toEqual([false]);
  });
});

describe("UpdatesDialog", () => {
  async function updates(methodology: Methodology = wstg, extra: Handlers = {}) {
    const api = mockApi(extra);
    const mounted = await mountWithApp(UpdatesDialog, "/methodologies", {
      modelValue: false,
      methodology,
    });
    await mounted.wrapper.setProps({ modelValue: true });
    await flushPromises();
    return { ...api, ...mounted };
  }

  it("says what is in use and that checking changes nothing", async () => {
    await updates();
    const text = document.body.textContent;
    expect(text).toContain("Update OWASP Web Security Testing Guide");
    expect(dialogName()).toBe("Update OWASP Web Security Testing Guide");
    expect(text).toContain("Now in use: snapshot 2026-11-23 (version 1)");
    expect(text).toContain("The latest checklist published by OWASP");
  });

  it("only offers a choice of source when upstream can be read", async () => {
    await updates({ ...wstg, can_update_from_upstream: false });
    expect(document.body.textContent).not.toContain("The latest checklist published by OWASP");
  });

  async function review(changes: Partial<UpdateCheck> = {}) {
    const mounted = await updates(wstg, {
      "GET /api/methodologies/wstg/updates?source=origin": { json: update(changes) },
    });
    await press("Check for an update");
    return mounted;
  }

  async function open(id: string) {
    const title = [...document.querySelectorAll<HTMLElement>(".v-expansion-panel-title")].find(
      (one) => one.textContent.includes(id),
    );
    title?.click();
    await flushPromises();
  }

  it("says what is in use, what is on offer and what applying it does", async () => {
    await review();
    const text = document.body.textContent.replace(/\s+/g, " ");
    expect(text).toContain(
      "Version 1, snapshot 2026-11-23, 133 tests, from the copy shipped with Blindspot",
    );
    expect(text).toContain(
      "Version 2, snapshot 2026-12-01, 134 tests, read from the copy that ships with this release",
    );
    expect(text).toContain("1 test changed: Tools, in order (1)");
    expect(text).toContain("Playbooks you wrote stay as you wrote them (1 of the tests above).");
    expect(text).toContain("pentests already created (3) keep the one they started with.");
    expect(text).toContain("Categories added (1)");
    expect(text).toContain("WSTG-NEW New things (2 tests)");
    expect(text).toContain("WSTG-OLD Old things (1 tests)");
    expect(text).toContain("Categories changed");
    expect(text).toContain("Order of categories");
    expect(text).toContain("Order of tests in WSTG-INFO");
    expect(text).not.toContain("goes back to that version");
    expect(dialogButton("Apply this update")).toBeDefined();
  });

  it("shows each changed value before and after, marked where they differ", async () => {
    await review();
    await open("WSTG-INFO-02");
    const panel = document.querySelector(".v-expansion-panel-text");
    expect(panel).not.toBeNull();
    const sides = (title: string) =>
      [...document.querySelectorAll(`.v-expansion-panel-text [data-side="${title}"]`)].map((one) =>
        one.textContent.replace(/\s+/g, ""),
      );
    expect(sides("Now")).toEqual(["Now−p.zapb.http", "NowNotset", "Now−Findit"]);
    expect(sides("After the update")).toEqual([
      "Aftertheupdate+o.zapb.http",
      "AftertheupdateLookclosely",
      "AftertheupdateNone",
    ]);
    expect(panel?.textContent).toContain("You wrote this test's playbook.");
  });

  it("shows what a new test says and what a removed one said", async () => {
    await review();
    await open("WSTG-INFO-99");
    expect(document.body.textContent).toContain("A new test");
    expect(document.querySelector('[data-side="Added"]')).not.toBeNull();
    await open("WSTG-INFO-98");
    expect(document.querySelector('[data-side="Removed"]')?.textContent).toContain("An old test");
  });

  it("leaves out the parts of an update that change nothing", async () => {
    await review({ diff: { ...noDiff, added: fullDiff.added } });
    const text = document.body.textContent;
    expect(text).toContain("Tests added (1)");
    for (const absent of ["Tests removed", "Tests changed", "Categories", "Details", "Order of"]) {
      expect(text).not.toContain(absent);
    }
  });

  it("orders only the tests when the categories keep their order", async () => {
    await review({ diff: { ...noDiff, test_order: fullDiff.test_order } });
    expect(document.body.textContent).toContain("Order of tests in WSTG-INFO");
    expect(document.body.textContent).not.toContain("Order of categories");
  });

  it.each([
    [{ restores: 1, older: true }, "This says the same as version 1."],
    [{ older: true }, "This is dated before the version in use."],
  ])("warns when applying would go back", async (changes, warning) => {
    await review({ ...changes, current_source: "elsewhere" });
    expect(document.body.textContent).toContain(warning);
    expect(document.body.textContent).toContain("from elsewhere");
  });

  it("says when there is nothing to update", async () => {
    await updates(wstg, {
      "GET /api/methodologies/wstg/updates?source=origin": {
        json: update({ changed: false, diff: noDiff }),
      },
    });
    await press("Check for an update");
    expect(document.body.textContent).toContain("Nothing to update: this is already the latest.");
    expect(dialogButton("Apply this update")).toBeUndefined();
  });

  it("looks at the upstream copy when asked, and forgets a check when the source changes", async () => {
    const { wrapper, calls } = await updates(wstg, {
      "GET /api/methodologies/wstg/updates?source=origin": { json: update() },
      "GET /api/methodologies/wstg/updates?source=upstream": {
        json: update({ source: "upstream", candidate_label: "upstream today" }),
      },
    });
    await press("Check for an update");
    expect(document.body.textContent).toContain("What applying it does");
    emitFrom(wrapper.getComponent({ name: "VRadioGroup" }), "update:modelValue", "upstream");
    await flushPromises();
    expect(document.body.textContent).not.toContain("What applying it does");
    await press("Check for an update");
    expect(
      calls.some((call) => call.key === "GET /api/methodologies/wstg/updates?source=upstream"),
    ).toBe(true);
    expect(document.body.textContent).toContain("upstream today");
  });

  it("applies the update that was shown, and no other", async () => {
    const { wrapper, calls } = await updates(wstg, {
      "GET /api/methodologies/wstg/updates?source=origin": { json: update() },
      "POST /api/methodologies/wstg/updates": { json: { ...wstg, version_number: 2 } },
    });
    await press("Check for an update");
    await press("Apply this update");
    expect(calls.find((call) => call.key === "POST /api/methodologies/wstg/updates")?.body).toEqual(
      {
        source: "origin",
        candidate_hash: "b".repeat(64),
        current_hash: "a".repeat(64),
      },
    );
    expect(wrapper.emitted("applied")).toEqual([[{ ...wstg, version_number: 2 }]]);
    expect(wrapper.emitted("update:modelValue")?.at(-1)).toEqual([false]);
  });

  it("says why an update was refused", async () => {
    const { wrapper } = await updates(wstg, {
      "GET /api/methodologies/wstg/updates?source=origin": { json: update() },
      "POST /api/methodologies/wstg/updates": {
        status: 409,
        json: { title: "The update changed since you looked" },
      },
    });
    await press("Check for an update");
    await press("Apply this update");
    expect(alertText()).toContain("The update changed since you looked");
    expect(wrapper.emitted("applied")).toBeUndefined();
  });

  it("says why a check failed", async () => {
    await updates(wstg, {
      "GET /api/methodologies/wstg/updates?source=origin": {
        status: 502,
        json: { title: "Upstream is down" },
      },
    });
    await press("Check for an update");
    expect(alertText()).toContain("Upstream is down");
    expect(dialogButton("Apply this update")).toBeUndefined();
  });

  it("starts clean each time it opens", async () => {
    const { wrapper } = await updates(wstg, {
      "GET /api/methodologies/wstg/updates?source=origin": { json: update() },
    });
    await press("Check for an update");
    expect(document.body.textContent).toContain("What applying it does");
    await wrapper.setProps({ modelValue: false });
    await wrapper.setProps({ modelValue: true });
    await flushPromises();
    expect(document.body.textContent).not.toContain("What applying it does");
  });

  it("does nothing when asked to apply before a check", async () => {
    const { wrapper } = await updates();
    const vm = wrapper.vm as unknown as { apply: () => Promise<void> };
    await vm.apply();
    expect(wrapper.emitted("applied")).toBeUndefined();
  });

  it("closes", async () => {
    const { wrapper } = await updates();
    await press("Close");
    expect(wrapper.emitted("update:modelValue")?.at(-1)).toEqual([false]);
  });
});

function order(changed = false): ExecutionOrder {
  return {
    changed,
    categories: [
      {
        id: "WSTG-INFO",
        name: "Information Gathering",
        tests: [
          { id: "WSTG-INFO-01", name: "Search engine discovery" },
          { id: "WSTG-INFO-02", name: "Fingerprint the web server" },
        ],
      },
      {
        id: "WSTG-ATHN",
        name: "Authentication",
        tests: [{ id: "WSTG-ATHN-01", name: "Credentials over an encrypted channel" }],
      },
    ],
  };
}

describe("the order agents work in", () => {
  const ORDER = "/api/methodologies/wstg/order";

  it("moves an item and describes the order for the server", () => {
    expect(moved([1, 2, 3], 0, 1)).toEqual([2, 1, 3]);
    expect(moved([1, 2, 3], 2, -1)).toEqual([1, 3, 2]);
    expect(orderBody(order().categories)).toEqual({
      categories: ["WSTG-INFO", "WSTG-ATHN"],
      tests: {
        "WSTG-INFO": ["WSTG-INFO-01", "WSTG-INFO-02"],
        "WSTG-ATHN": ["WSTG-ATHN-01"],
      },
    });
  });

  async function dialog(extra: Handlers = {}, canEdit = true) {
    const api = mockApi({ [`GET ${ORDER}`]: { json: order() }, ...extra });
    const mounted = await mountWithApp(OrderDialog, "/methodologies", {
      modelValue: true,
      methodologyId: "wstg",
      name: "WSTG",
      canEdit,
    });
    await flushPromises();
    return { ...api, ...mounted };
  }

  const click = async (label: string) => {
    const found = [...document.body.querySelectorAll<HTMLButtonElement>("button")].find(
      (one) => one.getAttribute("aria-label") === label || one.textContent.trim() === label,
    );
    expect(found, label).toBeDefined();
    found?.click();
    await flushPromises();
  };
  const names = () =>
    [...document.body.querySelectorAll(".bs-order-name")].map((one) => one.textContent.trim());

  it("moves categories and tests and saves the new order", async () => {
    const sent: unknown[] = [];
    const found = await dialog({
      [`PUT ${ORDER}`]: (body) => {
        sent.push(body);
        return { json: order(true) };
      },
    });
    expect(dialogButton("Save this order")?.disabled).toBe(true);
    await click("Move Authentication earlier");
    await click("Move Authentication later");
    await click("Tests of Information Gathering");
    await click("Move Search engine discovery later");
    await click("Move Search engine discovery earlier");
    await click("Move Fingerprint the web server earlier");
    expect(names()).toContain("WSTG-INFO-02 Fingerprint the web server");
    await click("Tests of Information Gathering");
    await click("Move Information Gathering later");
    await click("Save this order");
    expect(sent).toEqual([
      {
        categories: ["WSTG-ATHN", "WSTG-INFO"],
        tests: {
          "WSTG-ATHN": ["WSTG-ATHN-01"],
          "WSTG-INFO": ["WSTG-INFO-02", "WSTG-INFO-01"],
        },
      },
    ]);
    expect(found.wrapper.emitted("saved")).toEqual([["The order for WSTG is saved."]]);
    expect(document.body.textContent).toContain("This is not the checklist's own order.");
  });

  it.each([
    ["answer", { json: order(true) }],
    ["failure", { status: 500, json: { code: "x", title: "Old failure" } }],
  ])("ignores the late %s of a load it has repeated", async (_what, late) => {
    const slow = held();
    let first = true;
    const { wrapper } = await dialog({
      [`GET ${ORDER}`]: () => {
        if (!first) return { json: order() };
        first = false;
        return slow.reply;
      },
    });
    await wrapper.setProps({ modelValue: false });
    await wrapper.setProps({ modelValue: true });
    await flushPromises();
    const shown = names();
    slow.release(late);
    await flushPromises();
    expect(names()).toEqual(shown);
    expect(document.body.textContent).not.toContain("Old failure");
  });

  it("goes back to the checklist's order", async () => {
    const sent: unknown[] = [];
    const found = await dialog({
      [`GET ${ORDER}`]: { json: order(true) },
      [`PUT ${ORDER}`]: (body) => {
        sent.push(body);
        return { json: order() };
      },
    });
    await click("Use the checklist's order");
    expect(sent).toEqual([{}]);
    expect(found.wrapper.emitted("saved")).toEqual([["WSTG is back to the checklist's order."]]);
    expect(dialogButton("Use the checklist's order")).toBeUndefined();
    await click("Close");
    expect(found.wrapper.emitted("update:modelValue")).toEqual([[false]]);
  });

  it("is read only for a viewer", async () => {
    await dialog({}, false);
    expect(document.body.querySelector("[aria-label^='Move']")).toBeNull();
    expect(dialogButton("Save this order")).toBeUndefined();
  });

  it("says when the order cannot be read or saved", async () => {
    await dialog({ [`GET ${ORDER}`]: { status: 500, json: { title: "Broke" } } });
    expect(document.body.textContent).toContain("Broke");
    document.body.innerHTML = "";
    await dialog({
      [`PUT ${ORDER}`]: { status: 422, json: { title: "That order cannot be used" } },
    });
    await click("Move Authentication earlier");
    await click("Save this order");
    expect(document.body.textContent).toContain("That order cannot be used");
  });

  it("keeps only the newest answer when it is reopened, and closes on Escape", async () => {
    let asked = 0;
    const found = await dialog({
      [`GET ${ORDER}`]: () => {
        asked += 1;
        return asked === 2 ? { status: 500, json: { title: "Late" } } : { json: order() };
      },
    });
    const reopen = async () => {
      await found.wrapper.setProps({ modelValue: false });
      await found.wrapper.setProps({ modelValue: true });
    };
    await reopen();
    await reopen();
    await flushPromises();
    expect(asked).toBe(3);
    expect(document.body.textContent).not.toContain("Late");
    found.wrapper.getComponent(VDialog).vm.$emit("update:modelValue", false);
    await flushPromises();
    expect(found.wrapper.emitted("update:modelValue")).toEqual([[false]]);
  });

  it("is opened from the methodologies page and reports what was saved", async () => {
    const found = await page({ [`GET ${ORDER}`]: { json: order() } });
    button(found.wrapper, "Execution order")?.element.click();
    await flushPromises();
    expect(document.body.textContent).toContain("Execution order of");
    found.wrapper.findComponent(OrderDialog).vm.$emit("saved", "Saved it.");
    await flushPromises();
    expect(document.body.textContent).toContain("Saved it.");
    found.wrapper.findComponent(OrderDialog).vm.$emit("update:modelValue", false);
    await flushPromises();
    expect(found.wrapper.findComponent(OrderDialog).props("modelValue")).toBe(false);
  });
});
