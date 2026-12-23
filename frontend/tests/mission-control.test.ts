import { flushPromises, mount } from "@vue/test-utils";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { defineComponent, ref } from "vue";
import {
  FEED_LIMIT,
  REFRESH_AFTER_MS,
  counted,
  framesOf,
  parseFrame,
  planOf,
  shareOf,
  statusWord,
  useMissionControl,
  waitBefore,
  words,
} from "../src/missionControl";
import type { MissionTask } from "../src/api/types";
import MissionControlView from "../src/views/MissionControlView.vue";
import MissionStatus from "../src/views/mission/MissionStatus.vue";
import {
  MISSION,
  PENTEST,
  events,
  mission,
  pentest,
  stream,
  steps,
  tasks,
} from "../e2e/data/mission";
import { dialogButton, mountWithApp, viewer } from "./helpers";

const PATH = `/pentests/${PENTEST}/missions/${MISSION}`;
const BASE = `/api/pentests/${PENTEST}/missions/${MISSION}`;
const encoder = new TextEncoder();

// The composable on its own, to read its state.
const Host = defineComponent({
  setup: () => useMissionControl(ref(PENTEST), ref(MISSION)),
  render: () => null,
});

interface Feed {
  push: (text: string) => void;
  close: () => void;
  fail: () => void;
}

interface Server {
  mission: unknown;
  steps: unknown;
  tasks: unknown;
  killSwitch: boolean;
  refuse: number | null;
  posts: string[];
  puts: string[];
  failPost: boolean;
  feeds: Feed[];
  opened: string[];
  aborted: number;
  reads: number;
  failMission: boolean;
  ignoreAbort: boolean;
  hold: boolean;
  release: (() => void)[];
  noPentest: boolean;
}

// A server that answers the mission's requests and keeps its event stream open for the test to
// write to, close or break.
function serve(overrides: Partial<Server> = {}): Server {
  const server: Server = {
    mission,
    steps,
    tasks,
    killSwitch: false,
    refuse: null,
    posts: [],
    puts: [],
    failPost: false,
    feeds: [],
    opened: [],
    aborted: 0,
    reads: 0,
    failMission: false,
    ignoreAbort: false,
    hold: false,
    release: [],
    noPentest: false,
    ...overrides,
  };
  const json = (body: unknown, status = 200) =>
    Promise.resolve(
      new Response(JSON.stringify(body), {
        status,
        headers: { "Content-Type": "application/json" },
      }),
    );
  vi.stubGlobal(
    "fetch",
    vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const path = input as string;
      const method = init?.method ?? "GET";
      if (path.startsWith("/api/events/missions/")) {
        server.opened.push(path);
        if (server.refuse !== null) {
          return json(
            { code: "mission_not_found", title: "There is no such mission" },
            server.refuse,
          );
        }
        let control!: ReadableStreamDefaultController<Uint8Array>;
        const body = new ReadableStream<Uint8Array>({
          start(started) {
            control = started;
          },
        });
        init?.signal?.addEventListener("abort", () => {
          server.aborted++;
          if (!server.ignoreAbort) control.error(new DOMException("aborted", "AbortError"));
        });
        server.feeds.push({
          push: (text) => {
            control.enqueue(encoder.encode(text));
          },
          close: () => {
            control.close();
          },
          fail: () => {
            control.error(new Error("the connection dropped"));
          },
        });
        const answer = new Response(body, { headers: { "Content-Type": "text/event-stream" } });
        if (!server.hold) return Promise.resolve(answer);
        return new Promise<Response>((resolve) => {
          server.release.push(() => {
            resolve(answer);
          });
        });
      }
      if (method === "POST") {
        server.posts.push(path);
        return server.failPost ? json({ title: "Not now" }, 409) : json({});
      }
      if (method === "PUT") {
        const sent = typeof init?.body === "string" ? init.body : "";
        server.puts.push(path + sent);
        server.killSwitch = (JSON.parse(sent) as { on: boolean }).on;
        return json({ on: server.killSwitch });
      }
      if (path === `/api/pentests/${PENTEST}`) {
        return server.noPentest ? json({ title: "Gone" }, 404) : json(pentest);
      }
      if (path === BASE) {
        return server.failMission
          ? json({ title: "The database is down." }, 500)
          : json({ mission: server.mission, tasks: server.tasks });
      }
      if (path === `${BASE}/steps`) {
        server.reads++;
        return json({ steps: server.steps });
      }
      if (path === "/api/tools/policy") return json({ kill_switch: server.killSwitch });
      return Promise.reject(new Error(`no answer for ${method} ${path}`));
    }),
  );
  return server;
}

function show(state: "visible" | "hidden") {
  Object.defineProperty(document, "visibilityState", { configurable: true, value: state });
  document.dispatchEvent(new Event("visibilitychange"));
}

async function open(user?: typeof viewer, overrides: Partial<Server> = {}) {
  const server = serve(overrides);
  const mounted = await mountWithApp(MissionControlView, PATH, {}, user ? { user } : {});
  await flushPromises();
  return { server, ...mounted };
}

const link = (wrapper: { get: (s: string) => { text: () => string } }) =>
  wrapper.get("[data-test=link]").text();

interface Buttons {
  findAll: (
    selector: string,
  ) => { text: () => string; trigger: (event: string) => Promise<void> }[];
}

function click(wrapper: Buttons, label: string) {
  return wrapper
    .findAll("button")
    .find((one) => one.text() === label)
    ?.trigger("click");
}

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  show("visible");
});

describe("the words and numbers", () => {
  it("waits longer after each failure, up to a limit", () => {
    expect([0, 1, 2, 3, 4, 5, 9].map(waitBefore)).toEqual([
      1000, 2000, 4000, 8000, 15000, 15000, 15000,
    ]);
  });

  it("reads a block of a stream", () => {
    expect(parseFrame('id: 4\nevent: mission\ndata: {"a":1}')).toEqual({
      id: 4,
      name: "mission",
      data: { a: 1 },
    });
    expect(parseFrame('data: {"a":\ndata: 1}')).toEqual({
      id: null,
      name: "message",
      data: { a: 1 },
    });
    expect(parseFrame("id: x\ndata: 1")).toEqual({ id: null, name: "message", data: 1 });
    expect(parseFrame(": keep-alive")).toBeNull();
    expect(parseFrame("event: mission\ndata: {broken")).toBeNull();
  });

  it("gives whole blocks even when they arrive in pieces, and the last one without a blank line", async () => {
    const parts = [
      "id: 1\nevent: mission\nda",
      'ta: {"id":1}\n\nid: 2\nevent: m',
      'ission\ndata: {"id":2}',
    ];
    const body = new ReadableStream<Uint8Array>({
      start(control) {
        for (const part of parts) control.enqueue(encoder.encode(part));
        control.close();
      },
    });
    const seen: number[] = [];
    for await (const frame of framesOf(body)) seen.push(frame.id ?? 0);
    expect(seen).toEqual([1, 2]);
  });

  it("works out what share of a cap is used", () => {
    expect(shareOf(50, 200)).toBe(25);
    expect(shareOf(undefined, 200)).toBe(0);
    expect(shareOf(300, 200)).toBe(100);
    expect(shareOf(0, 0)).toBe(0);
    expect(shareOf(1, 0)).toBe(100);
  });

  it("draws the plan and writes a call's arguments", () => {
    const plan = planOf(tasks as MissionTask[]);
    expect(plan.summary).toContain("Two tests");
    expect(plan.categories).toHaveLength(1);
    expect(plan.categories[0]?.tests.map((one) => one.ref)).toEqual([
      "WSTG-INFO-02",
      "WSTG-INFO-03",
    ]);
    expect(planOf([])).toEqual({ summary: "", categories: [] });
    expect(words({ host: "a", ports: [80, 443] })).toBe("host: a, ports: [80,443]");
  });
});

describe("following a mission", () => {
  it("shows the mission, its plan, its tool calls and what is waiting, then each event as it comes", async () => {
    const { server, wrapper } = await open();
    expect(wrapper.get("h1").text()).toBe("Mission control");
    expect(wrapper.text()).toContain("A mission on Acme web app");
    expect(server.opened).toEqual([`/api/events/missions/${MISSION}?after=0`]);
    expect(link(wrapper)).toBe("Live");
    expect(wrapper.get("[data-test=status]").text()).toBe("Running");
    expect(wrapper.get("[data-test=meter-tokens]").text()).toContain("850,000 of 1,000,000 (85%)");
    expect(wrapper.get("[data-test=meter-cost]").text()).toContain("$10.00 of $10.00 (100%)");
    expect(wrapper.get("[data-test=meter-steps]").text()).toContain("50 of 200 (25%)");
    expect(wrapper.get("[data-test=meter-time]").text()).toContain("10 min of 60 min (17%)");
    expect(wrapper.text()).toContain("Two tests, starting with the information gathering.");
    expect(wrapper.text()).toContain("WSTG-INFO-02");
    expect(wrapper.text()).toContain("12,500 tokens · $0.25");
    expect(wrapper.text()).toContain("robots.txt lists two paths");
    const approvals = wrapper.get("[data-test=approvals]").text();
    expect(approvals).toContain("Fingerprint the web server: port_scan");
    expect(approvals).toContain("host: acme.example, ports: [80,443]");
    const rows = wrapper.findAll("tbody tr").map((one) => one.text());
    expect(rows).toHaveLength(3);
    expect(rows[0]).toContain("sql_probe");
    expect(rows[0]).toContain("Out of scope.");
    expect(rows[1]).toContain("An active tool needs a person.");
    expect(wrapper.get("[data-test=no-feed]").text()).toBe("Nothing has happened yet.");

    server.feeds[0]?.push(stream(events));
    await flushPromises();
    const feed = wrapper.get("[aria-label='Mission activity, newest first']").text();
    expect(feed).toContain("Mission started: 2 tests to run, 0 skipped.");
    expect(feed.indexOf("Step 2 is waiting")).toBeLessThan(feed.indexOf("Mission started"));
    // The plan is read again once, after the events that arrived together.
    expect(server.reads).toBe(1);
    await vi.advanceTimersByTimeAsync(REFRESH_AFTER_MS);
    expect(server.reads).toBe(2);
  });

  it("ignores a keep-alive, an event it does not know and a mission event that is not one", async () => {
    const { server, wrapper } = await open();
    server.feeds[0]?.push(": keep-alive\n\n");
    server.feeds[0]?.push('event: other\ndata: {"id":9,"type":"x"}\n\n');
    server.feeds[0]?.push('event: mission\ndata: "text"\n\n');
    server.feeds[0]?.push('event: mission\ndata: {"id":"x","type":"y"}\n\n');
    server.feeds[0]?.push("event: mission\ndata: null\n\n");
    await flushPromises();
    expect(wrapper.find("[data-test=no-feed]").exists()).toBe(true);
    expect(link(wrapper)).toBe("Live");
  });

  it("keeps only the latest events", async () => {
    const server = serve();
    const wrapper = mount(Host);
    await flushPromises();
    const many = Array.from({ length: FEED_LIMIT + 5 }, (_, index) => ({
      id: index + 1,
      task_id: null,
      type: "step_started",
      data: {},
      created_at: "2026-11-29T09:00:00Z",
    }));
    server.feeds[0]?.push(stream(many));
    await flushPromises();
    expect(wrapper.vm.feed).toHaveLength(FEED_LIMIT);
    expect(wrapper.vm.feed[0]?.id).toBe(6);
    wrapper.unmount();
  });

  it("says when the mission has ended and reads it one last time", async () => {
    const { server, wrapper } = await open();
    server.mission = { ...mission, status: "completed" };
    server.feeds[0]?.push(stream(events, "completed"));
    await flushPromises();
    expect(link(wrapper)).toBe("Finished");
    expect(wrapper.get("[data-test=status]").text()).toBe("Completed");
    expect(server.opened).toHaveLength(1);
    await vi.advanceTimersByTimeAsync(60_000);
    expect(server.opened).toHaveLength(1);
    expect(wrapper.find("[data-test=no-feed]").exists()).toBe(false);
  });
});

describe("when the connection drops", () => {
  it("says so, waits longer each time, and carries on from the last event it had", async () => {
    const { server, wrapper } = await open();
    server.feeds[0]?.push(stream(events));
    await flushPromises();
    server.feeds[0]?.close();
    await flushPromises();
    expect(link(wrapper)).toBe("Reconnecting…");
    await vi.advanceTimersByTimeAsync(999);
    expect(server.opened).toHaveLength(1);
    await vi.advanceTimersByTimeAsync(1);
    await flushPromises();
    expect(server.opened.at(-1)).toBe(`/api/events/missions/${MISSION}?after=2`);
    expect(link(wrapper)).toBe("Live");
    // A break before anything arrived again: the next wait is the first one again, because the
    // connection had been good.
    server.feeds[1]?.fail();
    await flushPromises();
    await vi.advanceTimersByTimeAsync(1000);
    expect(server.opened).toHaveLength(3);
    // Two failures in a row: the wait grows.
    server.refuse = 500;
    server.feeds[2]?.fail();
    await flushPromises();
    await vi.advanceTimersByTimeAsync(1000);
    await flushPromises();
    expect(server.opened).toHaveLength(4);
    expect(link(wrapper)).toBe("Reconnecting…");
    await vi.advanceTimersByTimeAsync(1999);
    expect(server.opened).toHaveLength(4);
    await vi.advanceTimersByTimeAsync(1);
    expect(server.opened).toHaveLength(5);
  });

  it("gives up when the mission is gone or may not be seen", async () => {
    const { server, wrapper } = await open(undefined, { refuse: 404 });
    expect(link(wrapper)).toBe("Finished");
    await vi.advanceTimersByTimeAsync(60_000);
    expect(server.opened).toHaveLength(1);
    expect(wrapper.text()).toContain("There is no such mission");
  });
});

describe("a tab nobody is looking at", () => {
  it("closes the stream and does nothing, and picks up where it was when it is seen again", async () => {
    const { server, wrapper } = await open();
    server.feeds[0]?.push(stream(events));
    await flushPromises();
    show("hidden");
    await flushPromises();
    expect(server.aborted).toBe(1);
    expect(link(wrapper)).toBe("Paused while this tab is hidden");
    const asked = server.reads;
    await vi.advanceTimersByTimeAsync(120_000);
    expect(server.reads).toBe(asked);
    expect(server.opened).toHaveLength(1);
    show("hidden"); // a second signal changes nothing
    show("visible");
    await flushPromises();
    expect(server.reads).toBe(asked + 1);
    expect(server.opened.at(-1)).toBe(`/api/events/missions/${MISSION}?after=2`);
    expect(link(wrapper)).toBe("Live");
    show("visible"); // already being followed
    await flushPromises();
    expect(server.opened).toHaveLength(2);
  });

  it("opens no stream when it starts hidden, and opens one when it is shown", async () => {
    show("hidden");
    const { server, wrapper } = await open();
    expect(server.opened).toHaveLength(0);
    expect(link(wrapper)).toBe("Paused while this tab is hidden");
    show("visible");
    await flushPromises();
    expect(server.opened).toHaveLength(1);
  });

  it("stops everything when the page is left", async () => {
    const { server, wrapper } = await open();
    wrapper.unmount();
    expect(server.aborted).toBe(1);
    const asked = server.reads;
    show("hidden");
    show("visible");
    await vi.advanceTimersByTimeAsync(60_000);
    expect(server.reads).toBe(asked);
    expect(server.opened).toHaveLength(1);
  });
});

describe("steering the mission", () => {
  it("lets an administrator approve and deny a step, and reads the mission again", async () => {
    const { server, wrapper } = await open();
    const reads = server.reads;
    await click(wrapper, "Approve");
    await flushPromises();
    await click(wrapper, "Deny");
    await flushPromises();
    expect(server.posts).toEqual([
      `${BASE}/steps/00000000-0000-7000-8000-0000000000f2/approve`,
      `${BASE}/steps/00000000-0000-7000-8000-0000000000f2/deny`,
    ]);
    expect(server.reads).toBe(reads + 2);
    expect(wrapper.find("[aria-label='Approve step 2']").exists()).toBe(true);
  });

  it("approves a category that waits for a review, and offers no plain resume", async () => {
    const { server, wrapper } = await open(undefined, {
      mission: { ...mission, status: "paused", review: "WSTG-CONF" },
    });
    expect(wrapper.find("[data-test=review]").exists()).toBe(true);
    expect(wrapper.findAll("button").some((one) => one.text() === "Resume")).toBe(false);
    await click(wrapper, "Approve and continue");
    await flushPromises();
    expect(server.posts).toEqual([`${BASE}/review/approve`]);
  });

  it("pauses a running mission, resumes a paused or stopped one, and cancels one that is not over", async () => {
    const { server, wrapper } = await open();
    expect(wrapper.findAll("button").some((one) => one.text() === "Resume")).toBe(false);
    await click(wrapper, "Pause");
    await flushPromises();
    await click(wrapper, "Cancel the mission");
    await flushPromises();
    expect(server.posts).toEqual([`${BASE}/pause`, `${BASE}/cancel`]);
    for (const status of ["paused", "stopped"]) {
      server.mission = { ...mission, status };
      show("hidden");
      show("visible");
      await flushPromises();
      expect(wrapper.findAll("button").some((one) => one.text() === "Resume")).toBe(true);
      expect(wrapper.findAll("button").some((one) => one.text() === "Pause")).toBe(false);
    }
    server.posts.length = 0;
    server.mission = { ...mission, status: "paused" };
    show("hidden");
    show("visible");
    await flushPromises();
    await click(wrapper, "Resume");
    await flushPromises();
    expect(server.posts).toEqual([`${BASE}/resume`]);
    for (const status of ["completed", "cancelled", "failed", "cancelling"]) {
      server.mission = { ...mission, status };
      show("hidden");
      show("visible");
      await flushPromises();
      expect(wrapper.findAll("button").some((one) => one.text() === "Cancel the mission")).toBe(
        false,
      );
    }
  });

  it("says why a step could not be answered and carries on", async () => {
    const { server, wrapper } = await open();
    server.failPost = true;
    await click(wrapper, "Approve");
    await flushPromises();
    expect(wrapper.get("[role=alert]").text()).toContain("Not now");
    expect(wrapper.find("[data-test=meter-steps]").exists()).toBe(true);
  });

  it("lets a viewer watch and nothing more", async () => {
    const { wrapper } = await open(viewer);
    const labels = wrapper.findAll("button").map((one) => one.text());
    expect(labels).not.toContain("Pause");
    expect(labels).not.toContain("Approve");
    expect(labels).not.toContain("Kill switch");
    expect(wrapper.get("[data-test=approvals]").text()).toContain("port_scan");
  });

  it("shows a share in a warning colour from 80% and an error colour at 100%", async () => {
    const { wrapper } = await mountWithApp(MissionStatus, "/", {
      mission,
      link: "live",
      canEdit: false,
      busy: false,
    });
    const colour = (key: string) =>
      wrapper.get(`[data-test=meter-${key}] .v-progress-linear__determinate`).classes().join(" ");
    expect(colour("steps")).toContain("bg-primary");
    expect(colour("tokens")).toContain("bg-warning");
    expect(colour("cost")).toContain("bg-error");
  });
});

describe("the kill switch", () => {
  it("asks first, then stops every tool and says so", async () => {
    const { server, wrapper } = await open();
    expect(wrapper.find("[data-test=kill-switch-on]").exists()).toBe(false);
    await click(wrapper, "Kill switch");
    await flushPromises();
    expect(document.body.textContent).toContain("Stop every tool now?");
    expect(server.puts).toEqual([]);
    dialogButton("Stop every tool")?.click();
    await flushPromises();
    expect(server.puts).toEqual(['/api/tools/policy/kill-switch{"on":true}']);
    expect(wrapper.get("[data-test=kill-switch-on]").text()).toContain("No tool runs");
    expect(wrapper.findAll("button").some((one) => one.text() === "Kill switch")).toBe(false);
  });

  it("is shown when it is already on, and an administrator can turn it off", async () => {
    const { server, wrapper } = await open(undefined, { killSwitch: true });
    expect(wrapper.get("[data-test=kill-switch-on]").text()).toContain(
      "until an administrator turns it off",
    );
    await click(wrapper, "Turn it off");
    await flushPromises();
    dialogButton("Turn the kill switch off")?.click();
    await flushPromises();
    expect(server.puts).toEqual(['/api/tools/policy/kill-switch{"on":false}']);
    expect(wrapper.find("[data-test=kill-switch-on]").exists()).toBe(false);
  });

  it("is shown to a viewer without a button", async () => {
    const { wrapper } = await open(viewer, { killSwitch: true });
    expect(wrapper.find("[data-test=kill-switch-on]").exists()).toBe(true);
    expect(wrapper.findAll("button").some((one) => one.text() === "Turn it off")).toBe(false);
  });
});

describe("what is not there", () => {
  it("says so for a mission with no plan, no calls and no events, and for one that ended quietly", async () => {
    const { server, wrapper } = await open(undefined, { steps: [] });
    server.mission = { ...mission, status: "completed" };
    expect(wrapper.get("[data-test=no-calls]").text()).toContain("No agent has asked for a tool");
    server.feeds[0]?.push(stream([], "completed"));
    await flushPromises();
    expect(wrapper.get("[data-test=no-feed]").text()).toBe("Nothing was recorded.");
  });

  it("shows only the latest hundred calls and says how many are left out", async () => {
    const many = Array.from({ length: 101 }, (_, index) => ({
      ...steps[0],
      id: `00000000-0000-7000-8000-${String(index).padStart(12, "0")}`,
      seq: index + 1,
      verdict: null,
      note: "",
    }));
    const { wrapper } = await open(undefined, { steps: many });
    expect(wrapper.findAll("tbody tr")).toHaveLength(100);
    expect(wrapper.text()).toContain("1 earlier call is not shown.");
    expect(wrapper.findAll("tbody tr")[0]?.text()).toContain("—");
  });

  it("says how many earlier calls there are when there are several", async () => {
    const many = Array.from({ length: 103 }, (_, index) => ({
      ...steps[0],
      id: `00000000-0000-7000-8000-${String(index).padStart(12, "0")}`,
      seq: index + 1,
    }));
    const { wrapper } = await open(undefined, { steps: many });
    expect(wrapper.text()).toContain("3 earlier calls are not shown.");
  });

  it("says so when there is no plan yet", async () => {
    const { wrapper } = await open(undefined, { tasks: [] });
    expect(wrapper.get("[data-test=no-plan]").text()).toContain("has not planned any test yet");
  });
});

describe("when something is missing or late", () => {
  it("says the mission could not be loaded and tries again when asked", async () => {
    const { server, wrapper } = await open(undefined, { failMission: true, noPentest: true });
    expect(wrapper.text()).toContain("Could not load the mission");
    expect(wrapper.text()).toContain("The database is down.");
    expect(wrapper.text()).toContain("A mission, followed live");
    server.failMission = false;
    await click(wrapper, "Try again");
    await flushPromises();
    expect(wrapper.get("[data-test=status]").text()).toBe("Running");
    expect(wrapper.find("[role=alert]").exists()).toBe(false);
  });

  it("keeps what it shows and says so when a later read fails", async () => {
    const { server, wrapper } = await open();
    server.failMission = true;
    show("hidden");
    show("visible");
    await flushPromises();
    expect(wrapper.get("[role=alert]").text()).toContain("The database is down.");
    expect(wrapper.get("[data-test=status]").text()).toBe("Running");
  });

  it("copes with a mission nothing has been counted for and a status it does not know", async () => {
    const { wrapper } = await open(undefined, {
      mission: { ...mission, status: "weird", spent: {} },
      tasks: tasks.map((one) => ({ ...one, status: "odd", spent: {} })),
      steps: steps.map((one) => ({ ...one, status: "strange" })),
    });
    expect(wrapper.get("[data-test=status]").text()).toBe("weird");
    expect(wrapper.get("[data-test=meter-steps]").text()).toContain("0 of 200 (0%)");
    expect(wrapper.get("[data-test=meter-tokens]").text()).toContain("0 of 1,000,000 (0%)");
    expect(wrapper.get("[data-test=meter-cost]").text()).toContain("$0.00 of $10.00 (0%)");
    expect(wrapper.get("[data-test=meter-time]").text()).toContain("0 s of 60 min (0%)");
    expect(wrapper.text()).toContain("0 tokens · $0.00");
    expect(wrapper.text()).toContain("odd");
    expect(wrapper.text()).toContain("strange");
    expect(statusWord("done")).toBe("Done");
    expect(counted(undefined)).toBe(0);
    expect(counted(3)).toBe(3);
  });

  it("shows a mission's reason for stopping", async () => {
    const { wrapper } = await open(undefined, {
      mission: { ...mission, status: "stopped", stop_reason: "The cost cap was reached." },
    });
    expect(wrapper.text()).toContain("The cost cap was reached.");
  });

  it("drops a read that a newer one has overtaken, and one that comes after leaving", async () => {
    const waiting: { path: string; resolve: (r: Response) => void; reject: (e: Error) => void }[] =
      [];
    vi.stubGlobal(
      "fetch",
      vi.fn(
        (input: string) =>
          new Promise<Response>((resolve, reject) => {
            waiting.push({ path: input, resolve, reject });
          }),
      ),
    );
    const reply = (body: unknown) =>
      new Response(JSON.stringify(body), { headers: { "Content-Type": "application/json" } });
    const ask = (path: string) => waiting.filter((one) => one.path === path);
    const wrapper = mount(Host);
    show("hidden");
    show("visible"); // a second read while the first is still out
    show("hidden");
    show("visible"); // and a third
    await flushPromises();
    const paused = { ...mission, status: "paused" };
    ask(BASE)[2]?.resolve(reply({ mission, tasks }));
    ask(`${BASE}/steps`)[2]?.resolve(reply({ steps }));
    ask("/api/tools/policy")[2]?.resolve(reply({ kill_switch: false }));
    await flushPromises();
    expect(wrapper.vm.mission?.status).toBe("running");
    // The first read answers late, and the second fails late: neither is shown.
    ask(BASE)[0]?.resolve(reply({ mission: paused, tasks }));
    ask(`${BASE}/steps`)[0]?.resolve(reply({ steps }));
    ask("/api/tools/policy")[0]?.resolve(reply({ kill_switch: true }));
    ask(BASE)[1]?.reject(new Error("late"));
    ask(`${BASE}/steps`)[1]?.resolve(reply({ steps }));
    ask("/api/tools/policy")[1]?.resolve(reply({ kill_switch: true }));
    await flushPromises();
    expect(wrapper.vm.mission?.status).toBe("running");
    expect(wrapper.vm.failure).toBe("");
    expect(wrapper.vm.killSwitch).toBe(false);
    wrapper.unmount();
    const before = waiting.length;
    expect(before).toBeGreaterThan(0);
    // Reading again after the page is gone changes nothing and shows nothing.
    void wrapper.vm.reload();
    ask(BASE).at(-1)?.reject(new Error("too late"));
    await flushPromises();
    expect(wrapper.vm.failure).toBe("");
  });

  it("does not open a stream that was answered after the tab was hidden", async () => {
    const { server, wrapper } = await open(undefined, { hold: true });
    show("hidden");
    await flushPromises();
    server.release[0]?.();
    await vi.advanceTimersByTimeAsync(60_000);
    expect(link(wrapper)).toBe("Paused while this tab is hidden");
    expect(server.opened).toHaveLength(1);
  });

  it("does not reconnect when a stream that was let go ends quietly", async () => {
    const { server } = await open(undefined, { ignoreAbort: true });
    show("hidden");
    server.feeds[0]?.close();
    await vi.advanceTimersByTimeAsync(60_000);
    expect(server.opened).toHaveLength(1);
  });

  it("ignores what a stream gives after it was let go", async () => {
    const { server, wrapper } = await open(undefined, { ignoreAbort: true });
    show("hidden");
    await flushPromises();
    server.feeds[0]?.push(stream(events));
    await flushPromises();
    expect(wrapper.find("[data-test=no-feed]").exists()).toBe(true);
    server.feeds[0]?.close();
    await vi.advanceTimersByTimeAsync(60_000);
    expect(server.opened).toHaveLength(1);
  });
});
