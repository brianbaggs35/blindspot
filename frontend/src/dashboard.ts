import { onBeforeUnmount, onMounted, ref } from "vue";
import { api, describe } from "./api/client";
import type { Severity } from "./api/types";

// What GET /api/dashboard gives (backend/app/dashboard/schemas.py).
export interface Posture {
  open_total: number;
  by_severity: Record<Severity, number>;
  fixed: number;
}

export interface RecentFinding {
  id: string;
  pentest_id: string;
  pentest_name: string;
  number: number;
  title: string;
  severity: Severity;
  status: string;
  created_at: string;
}

export interface CoverageCategory {
  id: string;
  name: string;
  covered: number;
  total: number;
}

export interface MissionCard {
  id: string;
  pentest_id: string;
  pentest_name: string;
  status: string;
  started_at: string | null;
  finished_at: string | null;
  updated_at: string;
  spent_usd: string | null;
  stop_reason: string;
}

export interface Approval {
  mission_id: string;
  step_id: string;
  pentest_id: string;
  pentest_name: string;
  tool: string;
  task: string;
  waiting_since: string;
}

export interface SpendProvider {
  id: string | null;
  name: string;
  cost_usd: string;
  budget_usd: string | null;
  hard_stop: boolean;
  calls: number;
}

export interface Problem {
  kind: "tool" | "provider";
  title: string;
  detail: string;
  href: string;
}

export interface Dashboard {
  generated_at: string;
  pentests: { total: number; draft: number; active: number };
  posture: Posture;
  recent_findings: RecentFinding[];
  coverage: { pentests: number; covered: number; total: number; categories: CoverageCategory[] };
  missions: { running: MissionCard[]; recent: MissionCard[] };
  approvals: { total: number; items: Approval[] };
  spend: {
    month_start: string;
    month_cost_usd: string;
    today_cost_usd: string;
    month_tokens: number;
    month_calls: number;
    unpriced_calls: number;
    providers: SpendProvider[];
  };
  problems: {
    total: number;
    items: Problem[];
    tools_ready: number;
    tools_total: number;
    providers_enabled: number;
  };
}

/** How often the page asks again while it is on screen. */
export const REFRESH_MS = 10_000;

/** Whole percent of `part` in `whole`; 0 when there is nothing to divide. */
export function percent(part: number, whole: number): number {
  return whole === 0 ? 0 : Math.round((part / whole) * 100);
}

/** The text of "3 of 10 tests". */
export function ratio(part: number, whole: number, noun: string): string {
  return `${String(part)} of ${String(whole)} ${noun}${whole === 1 ? "" : "s"}`;
}

/**
 * The dashboard and its freshness. It asks once now and then every REFRESH_MS while the tab is
 * visible, and at once when the tab comes back. An answer that arrives after a newer request was
 * made, or after the page was left, is dropped. A refresh that fails keeps what is shown and says so.
 */
export function useDashboard() {
  const data = ref<Dashboard | null>(null);
  const failure = ref("");
  const state = ref<"loading" | "error" | "ready">("loading");
  let latest = 0;
  let timer: ReturnType<typeof setTimeout> | undefined;
  let leftPage = false;

  async function load(): Promise<void> {
    const mine = ++latest;
    try {
      const found = await api<Dashboard>("GET", "/api/dashboard");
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

  function schedule(): void {
    clearTimeout(timer);
    if (leftPage || document.visibilityState !== "visible") return;
    timer = setTimeout(() => {
      void load().finally(schedule);
    }, REFRESH_MS);
  }

  function visibility(): void {
    if (document.visibilityState === "visible") {
      void load().finally(schedule);
    } else {
      clearTimeout(timer);
    }
  }

  function retry(): void {
    state.value = "loading";
    void load().finally(schedule);
  }

  onMounted(() => {
    document.addEventListener("visibilitychange", visibility);
    void load().finally(schedule);
  });
  onBeforeUnmount(() => {
    leftPage = true;
    latest += 1;
    clearTimeout(timer);
    document.removeEventListener("visibilitychange", visibility);
  });

  return { data, failure, state, retry };
}
