// Mission control: a mission followed live. The server keeps one stream open (server-sent events)
// and gives each event of the mission as it is written; the page keeps what is on screen current
// from them. A dropped stream is opened again from the last event seen, with a growing wait, and
// the page says so. A tab nobody is looking at keeps no stream open and does no work.
import { computed, onMounted, onUnmounted, ref, type Ref } from "vue";
import { STATUS_LABELS } from "./agents";
import { ApiError, api, describe, followStream } from "./api/client";
import type { Mission, MissionEvent, MissionStep, MissionTask } from "./api/types";

/** The events kept for the feed; the mission's own log has them all. */
export const FEED_LIMIT = 300;
/** Events that arrive close together make one refresh of the plan, not one each. */
export const REFRESH_AFTER_MS = 400;
const FIRST_WAIT_MS = 1000;
const LONGEST_WAIT_MS = 15_000;

export type Link = "connecting" | "live" | "reconnecting" | "away" | "ended";

export const LINK_WORDS: Record<Link, string> = {
  connecting: "Connecting…",
  live: "Live",
  reconnecting: "Reconnecting…",
  away: "Paused while this tab is hidden",
  ended: "Finished",
};

/** How long to wait before opening the stream again after the nth failure in a row. */
export function waitBefore(attempt: number): number {
  return Math.min(FIRST_WAIT_MS * 2 ** attempt, LONGEST_WAIT_MS);
}

/** The words for a status, as it came when it is not one that is known. */
export function statusWord(status: string): string {
  return new Map(Object.entries(STATUS_LABELS)).get(status) ?? status;
}

/** What a cap or a spend is when the server has not counted it yet. */
export function counted(value: number | undefined): number {
  return value ?? 0;
}

export interface Frame {
  id: number | null;
  name: string;
  data: unknown;
}

/** One block of a stream as a frame, or nothing for a comment (the keep-alive) or a broken block. */
export function parseFrame(block: string): Frame | null {
  let id: number | null = null;
  let name = "message";
  const data: string[] = [];
  for (const line of block.split("\n")) {
    if (line.startsWith("id: ")) id = Number(line.slice(4));
    else if (line.startsWith("event: ")) name = line.slice(7);
    else if (line.startsWith("data: ")) data.push(line.slice(6));
  }
  if (data.length === 0) return null;
  try {
    return { id: Number.isFinite(id) ? id : null, name, data: JSON.parse(data.join("\n")) };
  } catch {
    return null;
  }
}

/** The frames of a stream, whole blocks only: a block can arrive split across reads. */
export async function* framesOf(stream: ReadableStream<Uint8Array>): AsyncGenerator<Frame> {
  const reader = stream.getReader();
  const decoder = new TextDecoder();
  let pending = "";
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      pending += decoder.decode(value, { stream: true });
      const cut = pending.lastIndexOf("\n\n");
      if (cut < 0) continue;
      const whole = pending.slice(0, cut);
      pending = pending.slice(cut + 2);
      for (const block of whole.split("\n\n")) {
        const found = parseFrame(block);
        if (found !== null) yield found;
      }
    }
    const last = parseFrame(pending + decoder.decode());
    if (last !== null) yield last;
  } finally {
    reader.releaseLock();
  }
}

function isMissionEvent(data: unknown): data is MissionEvent {
  if (typeof data !== "object" || data === null) return false;
  const fields = data as Record<string, unknown>;
  return typeof fields["id"] === "number" && typeof fields["type"] === "string";
}

/** What share of a cap has been used, 0 to 100 (a cap of nothing counts as used up only once
 * something is spent). */
export function shareOf(spent: number | undefined, cap: number): number {
  const used = counted(spent);
  if (cap <= 0) return used > 0 ? 100 : 0;
  return Math.min(100, Math.round((used / cap) * 100));
}

export interface Plan {
  summary: string;
  categories: { category: MissionTask; tests: MissionTask[] }[];
}

/** The tasks as the page draws them: the commander's words, then each category with its tests. */
export function planOf(tasks: MissionTask[]): Plan {
  return {
    summary: tasks.find((one) => one.kind === "commander")?.summary ?? "",
    categories: tasks
      .filter((one) => one.kind === "category")
      .map((category) => ({
        category,
        tests: tasks.filter((one) => one.parent_id === category.id),
      })),
  };
}

/** A tool call's arguments in a line. */
export function words(request: Record<string, unknown>): string {
  return Object.entries(request)
    .map(([key, value]) => `${key}: ${typeof value === "string" ? value : JSON.stringify(value)}`)
    .join(", ");
}

/** The mission with its plan and tool calls, the feed of what happens, and the ways to steer it. */
export function useMissionControl(pentestId: Ref<string>, missionId: Ref<string>) {
  const mission = ref<Mission | null>(null);
  const tasks = ref<MissionTask[]>([]);
  const steps = ref<MissionStep[]>([]);
  const feed = ref<MissionEvent[]>([]);
  const link = ref<Link>("connecting");
  const failure = ref("");
  const loaded = ref(false);
  const busy = ref(false);
  const killSwitch = ref(false);

  const base = computed(() => `/api/pentests/${pentestId.value}/missions/${missionId.value}`);
  const waiting = computed(() => steps.value.filter((one) => one.status === "awaiting_approval"));

  let alive = true;
  let generation = 0;
  let cursor = 0;
  let attempt = 0;
  let controller: AbortController | undefined;
  let reconnect: ReturnType<typeof setTimeout> | undefined;
  let refreshing: ReturnType<typeof setTimeout> | undefined;
  let asked = 0;

  /** Whether a refresh is still the latest one and the page is still there to show it. */
  const current = (mine: number) => alive && mine === asked;

  async function refresh() {
    const mine = ++asked;
    try {
      const [found, list, policy] = await Promise.all([
        api<{ mission: Mission; tasks: MissionTask[] }>("GET", base.value),
        api<{ steps: MissionStep[] }>("GET", `${base.value}/steps`),
        api<{ kill_switch: boolean }>("GET", "/api/tools/policy"),
      ]);
      if (!current(mine)) return;
      mission.value = found.mission;
      tasks.value = found.tasks;
      steps.value = list.steps;
      killSwitch.value = policy.kill_switch;
      failure.value = "";
    } catch (error) {
      if (current(mine)) failure.value = describe(error);
    } finally {
      if (current(mine)) loaded.value = true;
    }
  }

  function refreshSoon() {
    clearTimeout(refreshing);
    refreshing = setTimeout(() => void refresh(), REFRESH_AFTER_MS);
  }

  function take(frame: Frame) {
    if (frame.name === "mission" && isMissionEvent(frame.data)) {
      cursor = Math.max(cursor, frame.data.id);
      feed.value.push(frame.data);
      if (feed.value.length > FEED_LIMIT) feed.value.shift();
      refreshSoon();
    }
  }

  async function follow(mine: number) {
    controller = new AbortController();
    try {
      const stream = await followStream(
        `/api/events/missions/${missionId.value}?after=${String(cursor)}`,
        controller.signal,
      );
      if (mine !== generation) return;
      link.value = "live";
      attempt = 0;
      for await (const frame of framesOf(stream)) {
        if (mine !== generation) return;
        if (frame.name === "end") {
          link.value = "ended";
          clearTimeout(refreshing);
          await refresh();
          return;
        }
        take(frame);
      }
    } catch (error) {
      if (mine !== generation) return;
      // The mission is gone or may not be seen: another try would only fail the same way.
      if (error instanceof ApiError && [403, 404].includes(error.status)) {
        failure.value = describe(error);
        link.value = "ended";
        return;
      }
    }
    if (mine !== generation) return;
    link.value = "reconnecting";
    reconnect = setTimeout(() => void follow(mine), waitBefore(attempt++));
  }

  function stop() {
    generation++;
    controller?.abort();
    clearTimeout(reconnect);
    clearTimeout(refreshing);
  }

  function start() {
    stop();
    link.value = "connecting";
    void follow(generation);
  }

  function watchTab() {
    if (document.visibilityState === "hidden") {
      stop();
      link.value = "away";
    } else if (link.value === "away") {
      attempt = 0;
      void refresh();
      start();
    }
  }

  async function act(path: string, body: object = {}) {
    busy.value = true;
    failure.value = "";
    try {
      await api("POST", `${base.value}/${path}`, body);
      await refresh();
    } catch (error) {
      failure.value = describe(error);
    } finally {
      busy.value = false;
    }
  }

  /** Stop every tool now, or let them run again. A failure is thrown, for the dialog to show. */
  async function setKillSwitch(on: boolean) {
    await api("PUT", "/api/tools/policy/kill-switch", { on });
    killSwitch.value = on;
    await refresh();
  }

  onMounted(() => {
    document.addEventListener("visibilitychange", watchTab);
    void refresh();
    if (document.visibilityState === "hidden") link.value = "away";
    else start();
  });

  onUnmounted(() => {
    alive = false;
    document.removeEventListener("visibilitychange", watchTab);
    stop();
  });

  return {
    mission,
    tasks,
    steps,
    feed,
    waiting,
    link,
    failure,
    loaded,
    busy,
    killSwitch,
    act,
    setKillSwitch,
    reload: refresh,
  };
}
