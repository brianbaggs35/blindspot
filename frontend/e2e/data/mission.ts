// A mission as the API gives it, for the unit tests and the Playwright specs. This file imports
// nothing, so both can use it.
export const PENTEST = "00000000-0000-7000-8000-0000000000a1";
export const MISSION = "00000000-0000-7000-8000-0000000000d1";
const CATEGORY = "00000000-0000-7000-8000-0000000000e1";
const TEST = "00000000-0000-7000-8000-0000000000e2";
const OTHER = "00000000-0000-7000-8000-0000000000e3";

export const pentest = { id: PENTEST, name: "Acme web app" };

export const mission = {
  id: MISSION,
  pentest_id: PENTEST,
  status: "running",
  budget: {
    steps: 200,
    steps_per_test: 20,
    tokens: 1_000_000,
    tokens_per_test: 100_000,
    cost_usd: 10,
    seconds: 3600,
    seconds_per_test: 600,
    concurrency: 2,
    verify_from: "high",
  },
  spent: { steps: 50, tokens: 850_000, cost_usd: 10, seconds: 600 },
  plan: { runs: 2, skipped: 0, max_risk: "active" },
  prompts: {},
  stop_reason: "",
  review: null,
  started_at: "2026-11-29T09:00:00Z",
  finished_at: null,
  created_at: "2026-11-29T08:59:00Z",
};

const task = {
  parent_id: null,
  phase: 0,
  position: 0,
  outcome: null,
  summary: "",
  spent: {},
};

export const tasks = [
  {
    ...task,
    id: "00000000-0000-7000-8000-0000000000e0",
    kind: "commander",
    ref: "",
    name: "Commander",
    status: "running",
    summary: "Two tests, starting with the information gathering.",
  },
  {
    ...task,
    id: CATEGORY,
    kind: "category",
    ref: "WSTG-INFO",
    name: "Information gathering",
    status: "running",
  },
  {
    ...task,
    id: TEST,
    parent_id: CATEGORY,
    kind: "test",
    ref: "WSTG-INFO-02",
    name: "Fingerprint the web server",
    status: "running",
    spent: { steps: 3, tokens: 12_500, cost_usd: 0.25, seconds: 40 },
  },
  {
    ...task,
    id: OTHER,
    parent_id: CATEGORY,
    kind: "test",
    ref: "WSTG-INFO-03",
    name: "Review the server metafiles",
    status: "done",
    summary: "robots.txt lists two paths that are not linked anywhere.",
    spent: { steps: 2, tokens: 3000, cost_usd: 0.05, seconds: 12 },
  },
];

const step = { verdict: null, result_id: null, note: "" };

export const steps = [
  {
    ...step,
    id: "00000000-0000-7000-8000-0000000000f1",
    task_id: OTHER,
    seq: 1,
    status: "done",
    tool: "http_probe",
    request: { url: "https://acme.example/robots.txt" },
    verdict: { decision: "auto", reason: "In scope and a safe tool." },
    created_at: "2026-11-29T09:01:00Z",
  },
  {
    ...step,
    id: "00000000-0000-7000-8000-0000000000f2",
    task_id: TEST,
    seq: 2,
    status: "awaiting_approval",
    tool: "port_scan",
    request: { host: "acme.example", ports: [80, 443] },
    verdict: { decision: "ask", reason: "An active tool needs a person." },
    created_at: "2026-11-29T09:02:00Z",
  },
  {
    ...step,
    id: "00000000-0000-7000-8000-0000000000f3",
    task_id: TEST,
    seq: 3,
    status: "denied",
    tool: "sql_probe",
    request: { url: "https://other.example/" },
    note: "Out of scope.",
    created_at: "2026-11-29T09:03:00Z",
  },
];

export const events = [
  {
    id: 1,
    task_id: null,
    type: "mission_started",
    data: { runs: 2, skipped: 0 },
    created_at: "2026-11-29T09:00:00Z",
  },
  {
    id: 2,
    task_id: TEST,
    type: "approval_needed",
    data: { seq: 2 },
    created_at: "2026-11-29T09:02:00Z",
  },
];

/** Events as a stream gives them, and the line that ends it. */
export function stream(list: readonly { id: number }[], end?: string): string {
  const blocks = list.map(
    (one) => `id: ${String(one.id)}\nevent: mission\ndata: ${JSON.stringify(one)}\n\n`,
  );
  if (end !== undefined) blocks.push(`event: end\ndata: ${JSON.stringify({ status: end })}\n\n`);
  return blocks.join("");
}
