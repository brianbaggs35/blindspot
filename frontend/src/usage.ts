import { onBeforeUnmount, onMounted, ref, watch } from "vue";
import { api, describe } from "./api/client";

// What GET /api/usage gives (backend/app/usage/schemas.py).
export interface Figures {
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

export interface Group extends Figures {
  key: string;
  label: string;
}

export interface Day extends Figures {
  day: string;
}

export type BudgetState = "ok" | "warning" | "over";

export interface Budget {
  provider_id: string;
  name: string;
  budget_usd: string;
  spent_usd: string;
  percent: number;
  state: BudgetState;
  hard_stop: boolean;
}

export interface UsageSummary {
  since: string;
  until: string;
  days: number;
  month_start: string;
  totals: Figures;
  by_day: Day[];
  by_provider: Group[];
  by_model: Group[];
  by_agent: Group[];
  by_pentest: Group[];
  budgets: Budget[];
}

export const RANGES = [7, 30, 90] as const;
export type Range = (typeof RANGES)[number];

export type Breakdown = "day" | "provider" | "model" | "agent" | "pentest";

export const BREAKDOWNS: readonly { value: Breakdown; title: string }[] = [
  { value: "day", title: "Day" },
  { value: "provider", title: "Provider" },
  { value: "model", title: "Model" },
  { value: "agent", title: "Agent" },
  { value: "pentest", title: "Pentest" },
];

const counts = new Intl.NumberFormat("en-US");
const days = new Intl.DateTimeFormat("en-US", { month: "short", day: "numeric", timeZone: "UTC" });

/** A count with thousands separators. */
export function count(value: number): string {
  return counts.format(value);
}

/** A share between 0 and 1 as a whole percent; a dash when there was nothing to share. */
export function rate(value: number | null): string {
  return value === null ? "—" : `${String(Math.round(value * 100))}%`;
}

/** A time in milliseconds, in seconds from a second up. */
export function latency(ms: number): string {
  return ms < 1000 ? `${String(ms)} ms` : `${(ms / 1000).toFixed(1)} s`;
}

/** "Nov 29" for a UTC day ("2026-11-29"). */
export function dayLabel(day: string): string {
  return days.format(new Date(`${day}T00:00:00Z`));
}

/** The tokens a call set sent in and got back, thinking included. */
export function tokensOf(figures: Figures): number {
  return figures.input_tokens + figures.output_tokens + figures.thinking_tokens;
}

/** The link that downloads the calls of the range as a CSV. */
export function exportLink(range: number): string {
  return `/api/usage/export?days=${String(range)}`;
}

/** A budget in words, for the alert and the list. */
export function budgetSentence(budget: Budget): string {
  const used = `${String(budget.percent)}% of its monthly budget`;
  if (budget.state === "over") {
    return budget.hard_stop
      ? `${budget.name} has used ${used}, so calls to it are stopped.`
      : `${budget.name} has used ${used}. It carries on, because the hard stop is off.`;
  }
  return budget.hard_stop
    ? `${budget.name} has used ${used}. Calls to it stop at 100%.`
    : `${budget.name} has used ${used}.`;
}

/**
 * The usage page's data for a range. Changing the range asks again; an answer that arrives after
 * a newer request, or after the page was left, is dropped. A failed refresh keeps what is shown.
 */
export function useUsage(initial: Range = 30) {
  const range = ref<Range>(initial);
  const data = ref<UsageSummary | null>(null);
  const failure = ref("");
  const state = ref<"loading" | "error" | "ready">("loading");
  let latest = 0;

  async function load(): Promise<void> {
    const mine = ++latest;
    try {
      const found = await api<UsageSummary>("GET", `/api/usage?days=${String(range.value)}`);
      if (mine !== latest) return;
      data.value = found;
      failure.value = "";
      state.value = "ready";
    } catch (error) {
      if (mine !== latest) return;
      failure.value = describe(error);
      state.value = data.value === null ? "error" : "ready";
    }
  }

  function retry(): void {
    state.value = "loading";
    void load();
  }

  watch(range, () => void load());
  onMounted(() => void load());
  onBeforeUnmount(() => {
    latest += 1;
  });

  return { range, data, failure, state, retry };
}
