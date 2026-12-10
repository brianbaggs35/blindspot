import { flushPromises } from "@vue/test-utils";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MISSION, PENTEST, mission, steps, tasks } from "../e2e/data/mission";
import AgentsCard from "../src/views/pentests/AgentsCard.vue";
import MissionNow from "../src/views/mission/MissionNow.vue";
import { mockApi, mountWithApp } from "./helpers";

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
});

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe("MissionNow", () => {
  async function show(status: string, over: { tasks?: unknown[]; steps?: unknown[] } = {}) {
    const { wrapper } = await mountWithApp(MissionNow, "/", {
      mission: { ...mission, status },
      tasks: over.tasks ?? tasks,
      steps: over.steps ?? steps,
    });
    return wrapper;
  }

  it("says how far the mission is and what each test is doing", async () => {
    const wrapper = await show("running");
    expect(wrapper.get("[data-test=headline]").text()).toBe(
      "1 of 2 tests done. Now: Fingerprint the web server.",
    );
    const text = wrapper.text();
    expect(text).toContain("1 done");
    expect(text).toContain("1 running");
    expect(text).toContain("0 findings so far");
    const doing = wrapper.findAll("[data-test=doing]");
    expect(doing).toHaveLength(1);
    expect(doing[0]?.text()).toContain("WSTG-INFO-02");
    expect(doing[0]?.text()).toContain("sql_probe was refused: Out of scope.");
    expect(doing[0]?.text()).toContain("2 steps so far");
  });

  it("shows tests that wait for a person, fail, and the one finding", async () => {
    const more = [
      ...tasks,
      { ...tasks[3], id: "w", ref: "WSTG-X-1", status: "waiting", outcome: null },
      { ...tasks[3], id: "f", ref: "WSTG-X-2", status: "failed", outcome: null },
      { ...tasks[3], id: "g", ref: "WSTG-X-3", status: "done", outcome: { findings: [{}] } },
    ];
    const wrapper = await show("running", { tasks: more });
    const text = wrapper.text();
    expect(text).toContain("1 waiting for a person");
    expect(text).toContain("1 failed");
    expect(text).toContain("1 finding so far");
  });

  it("says why nothing is working when the mission is paused", async () => {
    const wrapper = await show("paused", {
      tasks: tasks.filter((one) => one.status !== "running"),
    });
    expect(wrapper.get("[data-test=idle]").text()).toBe(
      "The mission is paused, so nothing is working.",
    );
    expect(wrapper.get("[data-test=headline]").text()).toContain("Paused.");
  });

  it("says so when a running mission has no test working at this moment", async () => {
    const wrapper = await show("running", { tasks: [], steps: [] });
    expect(wrapper.get("[data-test=idle]").text()).toBe("No test is working at this moment.");
  });
});

describe("the agents card on a pentest", () => {
  const BASE = `/api/pentests/${PENTEST}/missions`;

  function serve(status: string, listed = [{ ...mission, status }]) {
    return mockApi({
      [`GET ${BASE}`]: { json: { missions: listed } },
      [`GET ${BASE}/${MISSION}`]: { json: { mission: { ...mission, status }, tasks } },
      [`GET ${BASE}/${MISSION}/steps`]: { json: { steps } },
    });
  }

  async function card() {
    const mounted = await mountWithApp(AgentsCard, "/", { pentestId: PENTEST });
    await flushPromises();
    return mounted.wrapper;
  }

  it("shows a running mission's progress and the way to watch it live", async () => {
    serve("running");
    const wrapper = await card();
    expect(wrapper.get("[data-test=mission-status]").text()).toBe("Running");
    expect(wrapper.get("[data-test=mission-headline]").text()).toContain(
      "1 of 2 tests done. Now: Fingerprint the web server.",
    );
    expect(wrapper.findAll("[data-test=doing]")).toHaveLength(1);
    const links = wrapper.findAll("a").map((one) => one.attributes("href"));
    expect(links).toContain(`/pentests/${PENTEST}/missions/${MISSION}`);
    expect(wrapper.text()).toContain("0 findings so far");
  });

  it("keeps asking while the mission moves, and stops when the card goes", async () => {
    const { fetchMock } = serve("running");
    const wrapper = await card();
    const asked = () => fetchMock.mock.calls.length;
    const first = asked();
    await vi.advanceTimersByTimeAsync(4000);
    expect(asked()).toBeGreaterThan(first);
    wrapper.unmount();
    const after = asked();
    await vi.advanceTimersByTimeAsync(10_000);
    expect(asked()).toBe(after);
  });

  it("does not keep asking about a paused mission", async () => {
    const { fetchMock } = serve("paused");
    const wrapper = await card();
    expect(wrapper.get("[data-test=mission-headline]").text()).toContain("Paused.");
    const asked = fetchMock.mock.calls.length;
    await vi.advanceTimersByTimeAsync(10_000);
    expect(fetchMock.mock.calls).toHaveLength(asked);
  });

  it("sums up a finished mission without the live view", async () => {
    serve("completed");
    const wrapper = await card();
    expect(wrapper.find("[data-test=mission-status]").exists()).toBe(false);
    expect(wrapper.text()).toContain("1 mission. The latest started");
    expect(wrapper.text()).toContain("Completed");
    expect(wrapper.text()).not.toContain("Watch it live");
  });

  it("counts several missions", async () => {
    serve("completed", [
      { ...mission, status: "completed" },
      { ...mission, id: "older", status: "cancelled" },
    ]);
    expect((await card()).text()).toContain("2 missions. The latest started");
  });

  it("says one finding in the singular", async () => {
    const found = tasks.map((one) =>
      one.kind === "test" && one.status === "done" ? { ...one, outcome: { findings: [{}] } } : one,
    );
    mockApi({
      [`GET ${BASE}`]: { json: { missions: [mission] } },
      [`GET ${BASE}/${MISSION}`]: { json: { mission, tasks: found } },
      [`GET ${BASE}/${MISSION}/steps`]: { json: { steps } },
    });
    expect((await card()).text()).toContain("1 finding so far");
  });

  it("says when no agents were deployed, and when loading fails", async () => {
    serve("running", []);
    expect((await card()).text()).toContain("No agents have been deployed yet.");
    mockApi({ [`GET ${BASE}`]: { status: 500, json: { title: "Broke", detail: "no" } } });
    expect((await card()).text()).toContain("Could not load the missions");
  });
});
