import { flushPromises, type VueWrapper } from "@vue/test-utils";
import { afterEach, describe, expect, it, vi } from "vitest";
import PentestReportsView from "../src/views/PentestReportsView.vue";
import ReportsCard from "../src/views/pentests/ReportsCard.vue";
import ReportFormDialog from "../src/views/reports/ReportFormDialog.vue";
import { VSelect, VTextarea } from "vuetify/components";
import {
  closeSnackbar,
  dialogButton,
  fillDialog,
  held,
  mockApi,
  mountWithApp,
  submitDialog,
  viewer,
} from "./helpers";
import { pentest } from "./pentest-fixtures";
import { reportOf, summaryOf } from "./reports-fixtures";

type Handlers = Parameters<typeof mockApi>[0];

const BASE = "/api/pentests/p-1/reports";

afterEach(() => {
  vi.restoreAllMocks();
});

const read = (root: { text: () => string }) => root.text().replace(/\s+/g, " ");

function press(root: Pick<VueWrapper, "findAll">, label: string) {
  const found = root.findAll("button").find((one) => one.text() === label);
  if (found === undefined) throw new Error(`no ${label} button`);
  return found.trigger("click");
}

async function listPage(handlers: Handlers = {}, user = undefined as typeof viewer | undefined) {
  const api = mockApi({
    [`GET ${BASE}`]: { json: [summaryOf()] },
    "GET /api/pentests/p-1": { json: pentest() },
    ...handlers,
  });
  const mounted = await mountWithApp(
    PentestReportsView,
    "/pentests/p-1/reports",
    {},
    user ? { user } : {},
  );
  await flushPromises();
  return { ...api, ...mounted };
}

describe("PentestReportsView", () => {
  it("lists the reports with their template and latest version", async () => {
    const { wrapper } = await listPage();
    const text = read(wrapper);
    expect(text).toContain("Reports: Acme storefront");
    expect(text).toContain("Autumn pentest report");
    expect(text).toContain("Standard");
    expect(text).toContain("v1");
    expect(wrapper.find("a[href='/pentests/p-1/reports/r-1']").exists()).toBe(true);
  });

  it("says there are none, and what to do", async () => {
    const { wrapper } = await listPage({ [`GET ${BASE}`]: { json: [] } });
    expect(read(wrapper)).toContain("No reports yet");
  });

  it("says a report with no version yet has none", async () => {
    const { wrapper } = await listPage({
      [`GET ${BASE}`]: { json: [summaryOf({ latest_version: null })] },
    });
    expect(read(wrapper)).toContain("no version yet");
  });

  it("says what failed and tries again", async () => {
    let fail = true;
    const { wrapper } = await listPage({
      [`GET ${BASE}`]: () =>
        fail
          ? { status: 500, json: { code: "x", title: "Something went wrong" } }
          : { json: [summaryOf()] },
    });
    expect(read(wrapper)).toContain("Could not load the reports");
    fail = false;
    await press(wrapper, "Try again");
    await flushPromises();
    expect(read(wrapper)).toContain("Autumn pentest report");
  });

  it("gives a viewer nothing to change", async () => {
    const { wrapper } = await listPage({}, viewer);
    const buttons = wrapper.findAll("button").map((one) => one.text());
    expect(buttons).not.toContain("Write a report");
    expect(wrapper.findAll("[aria-label^='Delete']")).toHaveLength(0);
  });

  it("writes a report and shows it at once", async () => {
    const { wrapper, calls } = await listPage({
      [`GET ${BASE}`]: { json: [] },
      [`POST ${BASE}`]: { status: 201, json: reportOf({ id: "r-2", title: "New report" }) },
    });
    await press(wrapper, "Write a report");
    await flushPromises();
    await fillDialog({ "input[type=text]": "New report" });
    await submitDialog();
    expect(calls.find((one) => one.key === `POST ${BASE}`)?.body).toMatchObject({
      title: "New report",
      template: "standard",
    });
    expect(read(wrapper)).toContain("New report");
    expect(document.body.textContent).toContain("Report added.");
  });

  it("deletes a report after asking", async () => {
    const { wrapper, calls } = await listPage({
      [`DELETE /api/reports/r-1`]: { status: 204 },
    });
    await wrapper.get("[aria-label='Delete Autumn pentest report']").trigger("click");
    await flushPromises();
    dialogButton("Delete")?.click();
    await flushPromises();
    expect(calls.some((one) => one.key === "DELETE /api/reports/r-1")).toBe(true);
    expect(read(wrapper)).toContain("No reports yet");
    expect(document.body.textContent).toContain("Deleted.");
  });

  it("keeps the others listed after one is deleted, and lets the message be closed", async () => {
    const { wrapper } = await listPage({
      [`GET ${BASE}`]: { json: [summaryOf(), summaryOf({ id: "r-2", title: "Second" })] },
      "DELETE /api/reports/r-1": { status: 204 },
    });
    await wrapper.get("[aria-label='Delete Autumn pentest report']").trigger("click");
    await flushPromises();
    dialogButton("Delete")?.click();
    await flushPromises();
    expect(read(wrapper)).toContain("Second");
    expect(read(wrapper)).not.toContain("Autumn pentest report");
    await closeSnackbar(wrapper);
  });

  it("writes a report with the chosen template and summary", async () => {
    const { wrapper, calls } = await listPage({
      [`POST ${BASE}`]: { status: 201, json: reportOf({ id: "r-2" }) },
    });
    await press(wrapper, "Write a report");
    await flushPromises();
    const form = wrapper.getComponent(ReportFormDialog);
    await fillDialog({ "input[type=text]": "Board report" });
    form.getComponent(VSelect).vm.$emit("update:modelValue", "executive");
    form.getComponent(VTextarea).vm.$emit("update:modelValue", "All fine.");
    await flushPromises();
    await submitDialog();
    expect(calls.find((one) => one.key === `POST ${BASE}`)?.body).toEqual({
      title: "Board report",
      template: "executive",
      summary: "All fine.",
    });
  });

  it.each([
    ["a list", { json: [summaryOf({ title: "Old news" })] }],
    ["a failure", { status: 500, json: { code: "x", title: "Old failure" } }],
  ])("ignores %s that arrives after another pentest was asked for", async (_what, late) => {
    const slow = held();
    const { wrapper, router } = await listPage({
      [`GET ${BASE}`]: () => slow.reply,
      "GET /api/pentests/p-2/reports": { json: [summaryOf({ title: "Newer report" })] },
      "GET /api/pentests/p-2": { json: pentest() },
    });
    await router.push("/pentests/p-2/reports");
    await flushPromises();
    slow.release(late);
    await flushPromises();
    expect(read(wrapper)).toContain("Newer report");
    expect(read(wrapper)).not.toContain("Old");
  });

  it("cancels the form", async () => {
    const { wrapper } = await listPage();
    await press(wrapper, "Write a report");
    await flushPromises();
    dialogButton("Cancel")?.click();
    await flushPromises();
    expect(wrapper.getComponent(ReportFormDialog).props("modelValue")).toBe(false);
  });

  it("says why saving the form failed", async () => {
    const { wrapper } = await listPage({
      [`POST ${BASE}`]: { status: 409, json: { code: "x", title: "Too many reports" } },
    });
    await press(wrapper, "Write a report");
    await flushPromises();
    await fillDialog({ "input[type=text]": "x" });
    await submitDialog();
    expect(document.body.textContent).toContain("Too many reports");
  });
});

describe("ReportsCard", () => {
  const CARD = `GET ${BASE}`;

  async function card(handlers: Handlers) {
    mockApi(handlers);
    const mounted = await mountWithApp(ReportsCard, "/", { pentestId: "p-1" });
    await flushPromises();
    return mounted.wrapper;
  }

  it("says there are none yet", async () => {
    const wrapper = await card({ [CARD]: { json: [] } });
    expect(read(wrapper)).toContain("No reports yet");
    expect(wrapper.find("a[href='/pentests/p-1/reports']").exists()).toBe(true);
  });

  it("names the latest reports and their version", async () => {
    const wrapper = await card({
      [CARD]: {
        json: [summaryOf(), summaryOf({ id: "r-2", title: "Second", latest_version: null })],
      },
    });
    const text = read(wrapper);
    expect(text).toContain("2 reports written.");
    expect(text).toContain("Autumn pentest report");
    expect(text).toContain("v1");
    expect(text).toContain("Second");
    expect(text).toContain("no version yet");
    expect(wrapper.find("a[href='/pentests/p-1/reports/r-1']").exists()).toBe(true);
  });

  it("says what failed to load", async () => {
    const wrapper = await card({
      [CARD]: { status: 500, json: { code: "x", title: "Broke" } },
    });
    expect(read(wrapper)).toContain("Could not load the reports: Broke");
  });

  it.each([
    ["a list", { json: [summaryOf({ title: "Old news" })] }],
    ["a failure", { status: 500, json: { code: "x", title: "Old failure" } }],
  ])("ignores %s that arrives for the pentest it has left", async (_what, late) => {
    const slow = held();
    mockApi({
      [CARD]: () => slow.reply,
      "GET /api/pentests/p-2/reports": { json: [summaryOf({ title: "Newer report" })] },
    });
    const { wrapper } = await mountWithApp(ReportsCard, "/", { pentestId: "p-1" });
    await wrapper.setProps({ pentestId: "p-2" });
    await flushPromises();
    slow.release(late);
    await flushPromises();
    expect(read(wrapper)).toContain("Newer report");
    expect(read(wrapper)).not.toContain("Old");
  });

  it("reloads when the pentest changes", async () => {
    const { wrapper } = await mountWithApp(ReportsCard, "/", { pentestId: "p-1" });
    mockApi({ [`GET /api/pentests/p-2/reports`]: { json: [summaryOf({ pentest_id: "p-2" })] } });
    await wrapper.setProps({ pentestId: "p-2" });
    await flushPromises();
    expect(read(wrapper)).toContain("1 report written.");
  });
});
