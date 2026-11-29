import { onBeforeUnmount, onMounted, ref } from "vue";
import { api, describe } from "./api/client";
import type { Cve, CveEpss, CveFeed, CveKev, CveStatus } from "./api/types";
import { formatWhen } from "./format";

// What the CVE screens say: a CVE in words (never by colour alone), the lists of ids a person
// types, and the data-source status.

export const CVE_PATTERN = /^CVE-\d{4}-\d{4,19}$/;

/** Where a person can read the whole record. */
export function nvdLink(id: string): string {
  return `https://nvd.nist.gov/vuln/detail/${id}`;
}

/**
 * The CVE ids in a piece of text (separated by spaces, commas or lines), upper-cased and without
 * repeats; whatever is not a CVE id is returned apart, so the person can fix it.
 */
export function parseIds(text: string): { ids: string[]; bad: string[] } {
  const ids: string[] = [];
  const bad: string[] = [];
  for (const piece of text.split(/[\s,;]+/)) {
    const word = piece.trim().toUpperCase();
    if (word === "") continue;
    if (!CVE_PATTERN.test(word)) bad.push(piece);
    else if (!ids.includes(word)) ids.push(word);
  }
  return { ids, bad };
}

/** How a CVSS severity looks: a colour, and the word that always goes with it. */
export function cvssLook(severity: string | null): { color: string; label: string } {
  switch (severity) {
    case "critical":
      return { color: "error", label: "Critical" };
    case "high":
      return { color: "error", label: "High" };
    case "medium":
      return { color: "warning", label: "Medium" };
    case "low":
      return { color: "info", label: "Low" };
    default:
      return { color: "default", label: "Unrated" };
  }
}

/** "99.99%": a chance as a share, with no needless zeros, and never rounded up to a certainty. */
export function share(chance: number): string {
  const percent = chance >= 1 ? 100 : Math.min(99.99, chance * 100);
  return `${percent.toFixed(2).replace(/\.?0+$/, "")}%`;
}

export function epssWords(epss: CveEpss): string {
  return `${share(epss.score)} chance of being exploited in the next 30 days, more likely than ${share(epss.percentile)} of CVEs`;
}

export function kevWords(kev: CveKev): string {
  const due = kev.due === null ? "" : ` Due ${kev.due}.`;
  return `Known to be exploited: ${kev.vendor} ${kev.product}.${due}`;
}

/** The kind of the first line of a card: a CVE with no description yet says why. */
export function unknownWords(cve: Cve): string {
  return cve.notes.length > 0 ? cve.notes.join(" ") : "Nothing is known about this CVE yet.";
}

/** When a downloaded list was last refreshed, in words. */
export function feedWords(feed: CveFeed): string {
  if (feed.refreshed_at === null) return "Not downloaded yet";
  return `${String(feed.rows)} entries, downloaded ${formatWhen(feed.refreshed_at)}`;
}

/** How a data source is doing: for a person who needs to know whether to wait or to act. */
export function sourceWords(paused: boolean): string {
  return paused ? "Paused after repeated failures" : "Available";
}

/**
 * The status of the CVE data: how fresh each list is, which services are paused, and whether an
 * NVD key is set. A failed refresh keeps what is shown. An answer that arrives after the page was
 * left is dropped.
 */
export function useCveStatus() {
  const status = ref<CveStatus | null>(null);
  const failure = ref("");
  const state = ref<"loading" | "error" | "ready">("loading");
  const working = ref(false);
  let alive = true;

  async function load(): Promise<void> {
    try {
      const found = await api<CveStatus>("GET", "/api/cve/status");
      if (!alive) return;
      status.value = found;
      failure.value = "";
      state.value = "ready";
    } catch (error) {
      if (!alive) return;
      failure.value = describe(error);
      state.value = status.value === null ? "error" : "ready";
    }
  }

  function retry(): void {
    state.value = "loading";
    void load();
  }

  /** Download the lists now; the answer says how each went. */
  async function download(): Promise<void> {
    working.value = true;
    failure.value = "";
    try {
      const feeds = await api<CveFeed[]>("POST", "/api/cve/refresh");
      if (alive && status.value !== null) status.value = { ...status.value, feeds };
    } catch (error) {
      if (alive) failure.value = describe(error);
    } finally {
      working.value = false;
    }
  }

  /** Set the NVD key, or remove it with null. Throws the words to show when it fails. */
  async function saveKey(key: string | null): Promise<void> {
    status.value = await api<CveStatus>("PUT", "/api/cve/settings", { nvd_api_key: key });
  }

  onMounted(() => void load());
  onBeforeUnmount(() => {
    alive = false;
  });

  return { status, failure, state, working, retry, download, saveKey };
}
