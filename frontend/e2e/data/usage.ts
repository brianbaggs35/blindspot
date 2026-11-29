// What the usage page shows, as the API gives it (src/usage.ts has the types). This file imports
// nothing, so the Playwright specs and the unit tests can both use it.
interface Figures {
  calls: number;
  input_tokens: number;
  output_tokens: number;
  thinking_tokens: number;
  cache_read_tokens: number;
  cache_write_tokens: number;
  cost_usd: string;
  unpriced_calls: number;
  avg_latency_ms: number;
  cache_hit_rate: number | null;
}

export const none: Figures = {
  calls: 0,
  input_tokens: 0,
  output_tokens: 0,
  thinking_tokens: 0,
  cache_read_tokens: 0,
  cache_write_tokens: 0,
  cost_usd: "0",
  unpriced_calls: 0,
  avg_latency_ms: 0,
  cache_hit_rate: null,
};

const days = ["2026-11-27", "2026-11-28", "2026-11-29"];

export const empty = {
  since: "2026-11-27T00:00:00Z",
  until: "2026-11-30T00:00:00Z",
  days: 3,
  month_start: "2026-11-01T00:00:00Z",
  totals: none,
  by_day: days.map((day) => ({ ...none, day })),
  by_provider: [],
  by_model: [],
  by_agent: [],
  by_pentest: [],
  budgets: [],
};

function group(key: string, label: string, more: Partial<Figures> = {}) {
  return {
    ...none,
    key,
    label,
    calls: 4,
    input_tokens: 1200,
    output_tokens: 300,
    cache_read_tokens: 800,
    cache_write_tokens: 200,
    cost_usd: "1.25",
    avg_latency_ms: 450,
    cache_hit_rate: 0.4,
    ...more,
  };
}

export const busy = {
  ...empty,
  totals: {
    ...none,
    calls: 10,
    input_tokens: 5000,
    output_tokens: 1500,
    thinking_tokens: 250,
    cache_read_tokens: 3000,
    cache_write_tokens: 500,
    cost_usd: "3.5",
    unpriced_calls: 2,
    avg_latency_ms: 1840,
    cache_hit_rate: 0.35,
  },
  by_day: [
    { ...none, day: "2026-11-27" },
    { ...group("d", "d", { calls: 1, cost_usd: "0.01" }), day: "2026-11-28" },
    { ...group("d", "d", { calls: 9, cost_usd: "3.49", unpriced_calls: 2 }), day: "2026-11-29" },
  ],
  by_provider: [group("OpenAI", "OpenAI", { unpriced_calls: 1 }), group("Anthropic", "Anthropic")],
  by_model: [group("gpt-5", "gpt-5")],
  by_agent: [group("none", "No agent"), group("recon", "recon", { cache_hit_rate: null })],
  by_pentest: [group("p1", "Acme web app")],
  budgets: [
    {
      provider_id: "b1",
      name: "OpenAI",
      budget_usd: "10",
      spent_usd: "2",
      percent: 20,
      state: "ok",
      hard_stop: false,
    },
    {
      provider_id: "b2",
      name: "Anthropic",
      budget_usd: "10",
      spent_usd: "8.5",
      percent: 85,
      state: "warning",
      hard_stop: true,
    },
    {
      provider_id: "b3",
      name: "Local",
      budget_usd: "1",
      spent_usd: "1.5",
      percent: 150,
      state: "over",
      hard_stop: true,
    },
    {
      provider_id: "b4",
      name: "Spendy",
      budget_usd: "1",
      spent_usd: "1.5",
      percent: 150,
      state: "over",
      hard_stop: false,
    },
    {
      provider_id: "b5",
      name: "Careful",
      budget_usd: "10",
      spent_usd: "8.5",
      percent: 85,
      state: "warning",
      hard_stop: false,
    },
  ],
};
