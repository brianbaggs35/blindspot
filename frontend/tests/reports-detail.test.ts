import { flushPromises, type VueWrapper } from "@vue/test-utils";
import { afterEach, describe, expect, it, vi } from "vitest";
import PentestReportView from "../src/views/PentestReportView.vue";
import ReportFormDialog from "../src/views/reports/ReportFormDialog.vue";
import {
  closeSnackbar,
  dialogButton,
  expectAllToContain,
  expectNoneOfButtons,
  fillDialog,
  held,
  mockApi,
  mountWithApp,
  submitDialog,
  viewer,
} from "./helpers";
import { pentest } from "./pentest-fixtures";
import { contentOf, reportOf } from "./reports-fixtures";

type Handlers = Parameters<typeof mockApi>[0];

const BASE = "/api/reports/r-1";

afterEach(() => {
  vi.restoreAllMocks();
});

function press(root: Pick<VueWrapper, "findAll">, label: string) {
  const found = root.findAll("button").find((one) => one.text() === label);
  if (found === undefined) throw new Error(`no ${label} button`);
  return found.trigger("click");
}

const read = (root: { text: () => string }) => root.text().replace(/\s+/g, " ");

// A GET that 404s once (to exercise "try again"), then succeeds every time after.
function failsOnceThen<T>(title: string, json: () => T) {
  let failed = false;
  return () => {
    if (failed) return { json: json() };
    failed = true;
    return { status: 404, json: { code: "x", title } };
  };
}

async function detail(handlers: Handlers = {}, user = undefined as typeof viewer | undefined) {
  const api = mockApi({
    [`GET ${BASE}`]: { json: reportOf() },
    "GET /api/pentests/p-1": { json: pentest() },
    [`GET ${BASE}/versions/1`]: { json: contentOf() },
    ...handlers,
  });
  const mounted = await mountWithApp(
    PentestReportView,
    "/pentests/p-1/reports/r-1",
    {},
    user ? { user } : {},
  );
  await flushPromises();
  return { ...api, ...mounted };
}

describe("PentestReportView", () => {
  it("shows the report, its latest version and its export links", async () => {
    const { wrapper } = await detail();
    const text = read(wrapper);
    expect(wrapper.get("h1").text()).toContain("Autumn pentest report");
    expectAllToContain(text, [
      "Standard",
      "The storefront held up well, with one configuration gap.",
      "In scope",
      "https://shop.example.com",
      "Passed: 1",
      "Missing HSTS header",
      "High",
      "Credential scan",
      "1 credential found (kept sealed).",
    ]);
    expect(wrapper.find("a[href='/api/reports/r-1/versions/1/export?format=json']").exists()).toBe(
      true,
    );
    expect(wrapper.find("a[href='/api/reports/r-1/versions/1/export?format=pdf']").exists()).toBe(
      true,
    );
  });

  it("hides scope, method and the appendix for an executive template", async () => {
    const { wrapper } = await detail({
      [`GET ${BASE}`]: { json: reportOf({ template: "executive" }) },
    });
    const text = read(wrapper);
    expect(text).not.toContain("In scope");
    expect(text).not.toContain("Appendix");
    expect(text).toContain("Missing HSTS header");
  });

  it("says a report with no version yet has none to preview", async () => {
    const { wrapper } = await detail({
      [`GET ${BASE}`]: { json: reportOf({ versions: [] }) },
    });
    expect(read(wrapper)).toContain("No version has been generated yet.");
    expect(read(wrapper)).toContain("Generate a version to preview and export this report.");
  });

  it("says what failed and tries again", async () => {
    const { wrapper } = await detail({
      [`GET ${BASE}`]: failsOnceThen("No such report", reportOf),
    });
    expect(read(wrapper)).toContain("Could not load the report");
    await press(wrapper, "Try again");
    await flushPromises();
    expect(read(wrapper)).toContain("Autumn pentest report");
  });

  it("gives a viewer nothing to change", async () => {
    const { wrapper } = await detail({}, viewer);
    const buttons = wrapper.findAll("button").map((one) => one.text());
    expectNoneOfButtons(buttons, ["Change", "Delete", "Generate a new version"]);
  });

  it("generates a new version and previews it", async () => {
    const { wrapper, calls } = await detail({
      [`POST ${BASE}/versions`]: {
        status: 201,
        json: reportOf({
          versions: [
            { number: 2, generated_at: "2026-11-26T10:00:00Z", generated_by: "Ada Admin" },
            { number: 1, generated_at: "2026-11-25T10:00:00Z", generated_by: "Ada Admin" },
          ],
        }),
      },
      [`GET ${BASE}/versions/2`]: { json: contentOf({ meta: { ...contentOf().meta, number: 2 } }) },
    });
    await press(wrapper, "Generate a new version");
    await flushPromises();
    expect(calls.some((one) => one.key === `POST ${BASE}/versions`)).toBe(true);
    expect(calls.some((one) => one.key === `GET ${BASE}/versions/2`)).toBe(true);
    expect(document.body.textContent).toContain("Version generated.");
    expect(wrapper.find("a[href='/api/reports/r-1/versions/2/export?format=json']").exists()).toBe(
      true,
    );
  });

  it("says why generating a version failed", async () => {
    const { wrapper } = await detail({
      [`POST ${BASE}/versions`]: { status: 409, json: { code: "x", title: "Too many versions" } },
    });
    await press(wrapper, "Generate a new version");
    await flushPromises();
    expect(document.body.textContent).toContain("Too many versions");
  });

  it("switches the preview between versions", async () => {
    const { wrapper } = await detail({
      [`GET ${BASE}`]: {
        json: reportOf({
          versions: [
            { number: 2, generated_at: "2026-11-26T10:00:00Z", generated_by: "Ada Admin" },
            { number: 1, generated_at: "2026-11-25T10:00:00Z", generated_by: null },
          ],
        }),
      },
      [`GET ${BASE}/versions/2`]: {
        json: contentOf({ meta: { ...contentOf().meta, number: 2, summary: "Second summary" } }),
      },
    });
    expect(read(wrapper)).toContain("Second summary");
    await wrapper.get(".v-chip-group").findAll(".v-chip").at(1)?.trigger("click");
    await flushPromises();
    expect(read(wrapper)).toContain("The storefront held up well, with one configuration gap.");
  });

  it("says why a version could not be previewed", async () => {
    const { wrapper } = await detail({
      [`GET ${BASE}/versions/1`]: { status: 500, json: { code: "x", title: "Broke" } },
    });
    expect(read(wrapper)).toContain("Broke");
    expect(read(wrapper)).toContain("Autumn pentest report");
  });

  it("opens the form to change it and shows what was saved", async () => {
    const { wrapper } = await detail();
    await press(wrapper, "Change");
    await flushPromises();
    expect(document.body.textContent).toContain("Change the report");
    dialogButton("Cancel")?.click();
    await flushPromises();
    expect(wrapper.getComponent(ReportFormDialog).props("modelValue")).toBe(false);
  });

  it("saves a changed template through the form", async () => {
    const { wrapper, calls } = await detail({
      [`PATCH ${BASE}`]: { json: reportOf({ title: "Renamed" }) },
    });
    await press(wrapper, "Change");
    await flushPromises();
    await fillDialog({ "input[type=text]": "Renamed" });
    await submitDialog();
    expect(calls.find((one) => one.key === `PATCH ${BASE}`)?.body).toMatchObject({
      title: "Renamed",
    });
    expect(read(wrapper)).toContain("Renamed");
    expect(document.body.textContent).toContain("Saved.");
  });

  it("deletes the report after asking, and goes back to the list", async () => {
    const { wrapper, calls, router } = await detail({
      [`DELETE ${BASE}`]: { status: 204 },
    });
    await press(wrapper, "Delete");
    await flushPromises();
    dialogButton("Delete")?.click();
    await flushPromises();
    expect(calls.some((one) => one.key === `DELETE ${BASE}`)).toBe(true);
    await vi.waitFor(() => {
      expect(router.currentRoute.value.name).toBe("pentest-reports");
    });
  });

  it("reloads when the report in the route changes", async () => {
    const { router, calls } = await detail({
      "GET /api/reports/r-2": { json: reportOf({ id: "r-2" }) },
      "GET /api/reports/r-2/versions/1": { json: contentOf() },
    });
    await router.push("/pentests/p-1/reports/r-2");
    await flushPromises();
    expect(calls.some((one) => one.key === "GET /api/reports/r-2")).toBe(true);
  });

  it("shows a bare finding, a sealed piece of evidence and a graded result", async () => {
    const base = contentOf();
    const [finding] = base.findings;
    if (!finding) throw new Error("the fixture has a finding");
    const { wrapper } = await detail({
      [`GET ${BASE}/versions/1`]: {
        json: contentOf({
          meta: { ...base.meta, summary: "", generated_by: null },
          scope: { ...base.scope, out_of_scope: [] },
          findings: [
            {
              ...finding,
              cve_ids: ["CVE-2026-0001"],
              evidence: [
                { kind: "file", title: "Capture", body: null, sealed: true },
                { kind: "http", title: "Request", body: "GET /", sealed: false },
              ],
            },
            {
              ...finding,
              number: 2,
              title: "Bare one",
              target: "",
              description: "",
              remediation: "",
              evidence: [],
            },
          ],
          results: [
            {
              title: "Port scan",
              tool_id: null,
              status: "ok",
              top_severity: "low",
              issue_count: 1,
              ran_at: "2026-11-25T09:00:00Z",
              summary: ["One port is open."],
            },
          ],
        }),
      },
    });
    for (const title of wrapper.findAll(".v-expansion-panel-title")) await title.trigger("click");
    await flushPromises();
    const text = read(wrapper);
    expectAllToContain(text, [
      "No summary was written.",
      "CVEs: CVE-2026-0001",
      "Capture (file) · sealed",
      "Bare one",
      "Port scanLow",
    ]);
    expect(text).not.toContain("Out of scope");
  });

  it("says when a version has neither findings nor results", async () => {
    const { wrapper } = await detail({
      [`GET ${BASE}/versions/1`]: { json: contentOf({ findings: [], results: [] }) },
    });
    expectAllToContain(read(wrapper), ["No findings were recorded.", "No results were recorded."]);
  });

  it("previews nothing when generating leaves no version, and lets the message be closed", async () => {
    const { wrapper, calls } = await detail({
      [`POST ${BASE}/versions`]: { status: 201, json: reportOf({ versions: [] }) },
    });
    await press(wrapper, "Generate a new version");
    await flushPromises();
    expect(calls.filter((one) => one.key === `GET ${BASE}/versions/1`)).toHaveLength(1);
    await closeSnackbar(wrapper);
  });

  it.each([
    ["the report", `GET ${BASE}`, { json: reportOf({ title: "Old news" }) }],
    ["its pentest", "GET /api/pentests/p-1", { json: pentest() }],
    ["a failure", `GET ${BASE}`, { status: 500, json: { code: "x", title: "Old failure" } }],
  ])("ignores %s that arrives after another report was asked for", async (_what, key, late) => {
    const slow = held();
    let first = true;
    const answer = () => {
      if (!first) return { json: pentest() };
      first = false;
      return slow.reply;
    };
    const { wrapper, router } = await detail({
      [key]: answer,
      "GET /api/reports/r-2": { json: reportOf({ id: "r-2", title: "Newer report" }) },
      "GET /api/reports/r-2/versions/1": { json: contentOf() },
    });
    await router.push("/pentests/p-1/reports/r-2");
    await flushPromises();
    slow.release(late);
    await flushPromises();
    expect(wrapper.get("h1").text()).toContain("Newer report");
    expect(read(wrapper)).not.toContain("Old");
  });
});
