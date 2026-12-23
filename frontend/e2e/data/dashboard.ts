// What the overview shows, as the API gives it (src/dashboard.ts has the types). This file imports
// nothing, so the Playwright specs and the unit tests can both use it.
export const PENTEST = "00000000-0000-7000-8000-0000000000a1";

export const empty = {
  generated_at: "2026-11-29T10:00:00Z",
  pentests: { total: 0, draft: 0, active: 0 },
  posture: {
    open_total: 0,
    by_severity: { critical: 0, high: 0, medium: 0, low: 0, info: 0 },
    fixed: 0,
  },
  recent_findings: [],
  coverage: { pentests: 0, covered: 0, total: 0, categories: [] },
  missions: { running: [], recent: [] },
  approvals: { total: 0, items: [] },
  spend: {
    month_start: "2026-11-01T00:00:00Z",
    month_cost_usd: "0",
    today_cost_usd: "0",
    month_tokens: 0,
    month_calls: 0,
    unpriced_calls: 0,
    providers: [],
  },
  problems: { total: 0, items: [], tools_ready: 0, tools_total: 0, providers_enabled: 0 },
};

const mission = {
  id: "00000000-0000-7000-8000-0000000000b1",
  pentest_id: PENTEST,
  pentest_name: "Acme web app",
  status: "running",
  started_at: "2026-11-29T09:00:00Z",
  finished_at: null,
  updated_at: "2026-11-29T09:30:00Z",
  spent_usd: "1.5",
  stop_reason: "",
  review: null,
};

export const busy = {
  ...empty,
  pentests: { total: 2, draft: 1, active: 1 },
  posture: {
    open_total: 4,
    by_severity: { critical: 1, high: 2, medium: 1, low: 0, info: 0 },
    fixed: 3,
  },
  recent_findings: [
    {
      id: "00000000-0000-7000-8000-0000000000c1",
      pentest_id: PENTEST,
      pentest_name: "Acme web app",
      number: 7,
      title: "SQL injection in search",
      severity: "critical",
      status: "confirmed",
      created_at: "2026-11-29T08:00:00Z",
    },
  ],
  coverage: {
    pentests: 1,
    covered: 30,
    total: 120,
    categories: [{ id: "INPV", name: "Input validation", covered: 10, total: 20 }],
  },
  missions: {
    running: [mission, { ...mission, id: "m4", status: "mystery", started_at: null }],
    recent: [
      { ...mission, id: "m2", status: "succeeded", finished_at: "2026-11-28T10:00:00Z" },
      { ...mission, id: "m3", status: "mystery", spent_usd: null, finished_at: null },
    ],
  },
  approvals: {
    total: 3,
    items: [
      {
        mission_id: mission.id,
        step_id: "00000000-0000-7000-8000-0000000000d1",
        pentest_id: PENTEST,
        pentest_name: "Acme web app",
        tool: "sqlmap",
        task: "Test the search box",
        waiting_since: "2026-11-29T09:45:00Z",
      },
    ],
  },
  spend: {
    month_start: "2026-11-01T00:00:00Z",
    month_cost_usd: "12.5",
    today_cost_usd: "1.5",
    month_tokens: 1_234_567,
    month_calls: 40,
    unpriced_calls: 2,
    providers: [
      {
        id: "p1",
        name: "Anthropic",
        cost_usd: "12.5",
        budget_usd: "10",
        hard_stop: false,
        calls: 38,
      },
      {
        id: "p2",
        name: "OpenAI",
        cost_usd: "1",
        budget_usd: "100",
        hard_stop: true,
        calls: 1,
      },
      {
        id: null,
        name: "Removed provider",
        cost_usd: "0.5",
        budget_usd: null,
        hard_stop: false,
        calls: 1,
      },
    ],
  },
  problems: {
    total: 3,
    items: [
      { kind: "tool", title: "nmap cannot run", detail: "It is not installed.", href: "/tools" },
    ],
    tools_ready: 4,
    tools_total: 5,
    providers_enabled: 1,
  },
};
