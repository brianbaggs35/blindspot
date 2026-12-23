import { onBeforeUnmount, onMounted, ref } from "vue";
import { api, describe } from "./api/client";

// What GET /api/status gives (backend/app/status/schemas.py).
export type State = "ok" | "warning" | "down" | "off";

export interface Fact {
  label: string;
  value: string;
}

export interface Part {
  id: string;
  name: string;
  state: State;
  summary: string;
  facts: Fact[];
  href: string | null;
}

export interface SystemStatus {
  overall: State;
  checked_at: string;
  release: string;
  uptime_seconds: number;
  components: Part[];
  versions: { name: string; version: string }[];
}

/** How often the page asks again while it is on screen. */
export const REFRESH_MS = 15_000;

/** A state as a colour and the word that always goes with it, never colour alone. */
export function stateLook(state: State): { color: string; label: string } {
  switch (state) {
    case "ok":
      return { color: "success", label: "Working" };
    case "warning":
      return { color: "warning", label: "Needs attention" };
    case "down":
      return { color: "error", label: "Not working" };
    case "off":
      return { color: "default", label: "Off" };
  }
}

export const OVERALL_WORDS: Record<State, string> = {
  ok: "Everything that is switched on is working.",
  warning: "Blindspot works, but some things need attention.",
  down: "Part of Blindspot is not working.",
  off: "Nothing is switched on.",
};

/**
 * The status and its freshness. It asks now and then every REFRESH_MS while the tab is visible.
 * An answer that arrives after a newer request, or after the page was left, is dropped. A refresh
 * that fails keeps what is shown and says so.
 */
export function useStatus() {
  const data = ref<SystemStatus | null>(null);
  const failure = ref("");
  const state = ref<"loading" | "error" | "ready">("loading");
  const checking = ref(false);
  let latest = 0;
  let timer: ReturnType<typeof setTimeout> | undefined;
  let leftPage = false;

  async function load(): Promise<void> {
    const mine = ++latest;
    checking.value = true;
    try {
      const found = await api<SystemStatus>("GET", "/api/status");
      if (mine !== latest) return;
      data.value = found;
      failure.value = "";
      state.value = "ready";
    } catch (error) {
      if (mine !== latest) return;
      failure.value = describe(error);
      state.value = data.value === null ? "error" : "ready";
    } finally {
      if (mine === latest) checking.value = false;
    }
  }

  function schedule(): void {
    clearTimeout(timer);
    if (leftPage || document.visibilityState !== "visible") return;
    timer = setTimeout(() => {
      void load().finally(schedule);
    }, REFRESH_MS);
  }

  function refresh(): void {
    if (state.value === "error") state.value = "loading";
    void load().finally(schedule);
  }

  function visibility(): void {
    if (document.visibilityState === "visible") refresh();
    else clearTimeout(timer);
  }

  onMounted(() => {
    document.addEventListener("visibilitychange", visibility);
    refresh();
  });
  onBeforeUnmount(() => {
    leftPage = true;
    latest += 1;
    clearTimeout(timer);
    document.removeEventListener("visibilitychange", visibility);
  });

  return { data, failure, state, checking, refresh };
}
