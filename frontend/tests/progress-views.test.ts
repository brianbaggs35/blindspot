import { flushPromises } from "@vue/test-utils";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MISSION, PENTEST, mission, steps, tasks } from "../e2e/data/mission";
import AgentsCard from "../src/views/pentests/AgentsCard.vue";
import MissionNow from "../src/views/mission/MissionNow.vue";
import ReviewCard from "../src/views/mission/ReviewCard.vue";
import { dialogButton, mockApi, mountWithApp, viewer } from "./helpers";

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

  it("counts a single step as one", async () => {
    const running = tasks.find((one) => one.kind === "test" && one.status === "running");
    const wrapper = await show("running", {
      steps: steps.filter((one) => one.task_id === running?.id).slice(0, 1),
    });
    expect(wrapper.get("[data-test=doing]").text()).toContain("1 step so far");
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

  it("warns that nothing is being tested until agents are deployed on a running pentest", async () => {
    serve("running", []);
    const mounted = await mountWithApp(AgentsCard, "/", {
      pentestId: PENTEST,
      pentestStatus: "running",
    });
    await flushPromises();
    expect(mounted.wrapper.text()).toContain("nothing is being tested yet");
    const links = mounted.wrapper.findAll("a").map((one) => one.attributes("href"));
    expect(links).toContain(`/pentests/${PENTEST}/agents?deploy=1`);

    const read = await mountWithApp(
      AgentsCard,
      "/",
      { pentestId: PENTEST, pentestStatus: "running" },
      { user: viewer },
    );
    await flushPromises();
    expect(read.wrapper.text()).toContain("nothing is being tested yet");
    const theirs = read.wrapper.findAll("a").map((one) => one.attributes("href"));
    expect(theirs).not.toContain(`/pentests/${PENTEST}/agents?deploy=1`);
  });

  it("says why a mission stopped", async () => {
    serve("stopped", [
      { ...mission, status: "stopped", stop_reason: "No model is set for test agents" },
    ]);
    const wrapper = await card();
    expect(wrapper.get("[data-test=stop-reason]").text()).toBe("No model is set for test agents");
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

  describe("steering the agents from the pentest", () => {
    function steerable(status: string, extra: Parameters<typeof mockApi>[0] = {}) {
      return mockApi({
        [`GET ${BASE}`]: { json: { missions: [{ ...mission, status }] } },
        [`GET ${BASE}/${MISSION}`]: { json: { mission: { ...mission, status }, tasks } },
        [`GET ${BASE}/${MISSION}/steps`]: { json: { steps } },
        ...extra,
      });
    }

    const labels = (wrapper: Awaited<ReturnType<typeof card>>) =>
      wrapper.findAll("button").map((one) => one.text());

    it("pauses a running mission and looks again", async () => {
      const api = steerable("running", { [`POST ${BASE}/${MISSION}/pause`]: { json: mission } });
      const wrapper = await card();
      expect(labels(wrapper)).toContain("Pause the agents");
      expect(labels(wrapper)).not.toContain("Resume the agents");
      const before = api.calls.filter((one) => one.key === `GET ${BASE}`).length;
      await wrapper
        .findAll("button")
        .find((one) => one.text() === "Pause the agents")
        ?.trigger("click");
      await flushPromises();
      expect(api.calls.map((one) => one.key)).toContain(`POST ${BASE}/${MISSION}/pause`);
      expect(api.calls.filter((one) => one.key === `GET ${BASE}`)).toHaveLength(before + 1);
    });

    it("resumes a paused mission, and one that stopped on a cap", async () => {
      for (const status of ["paused", "stopped"]) {
        const api = steerable(status, {
          [`POST ${BASE}/${MISSION}/resume`]: { json: mission },
        });
        const wrapper = await card();
        expect(labels(wrapper)).not.toContain("Pause the agents");
        await wrapper
          .findAll("button")
          .find((one) => one.text() === "Resume the agents")
          ?.trigger("click");
        await flushPromises();
        expect(api.calls.map((one) => one.key)).toContain(`POST ${BASE}/${MISSION}/resume`);
      }
    });

    it("says why a mission could not be resumed", async () => {
      steerable("paused", {
        [`POST ${BASE}/${MISSION}/resume`]: {
          status: 409,
          json: { code: "pentest_not_running", title: "The pentest is not running" },
        },
      });
      const wrapper = await card();
      await wrapper
        .findAll("button")
        .find((one) => one.text() === "Resume the agents")
        ?.trigger("click");
      await flushPromises();
      expect(wrapper.get("[role=alert]").text()).toContain("The pentest is not running");
    });

    it("asks before it stops the agents, then stops them", async () => {
      const api = steerable("running", { [`POST ${BASE}/${MISSION}/cancel`]: { json: mission } });
      const wrapper = await card();
      await wrapper
        .findAll("button")
        .find((one) => one.text() === "Stop the agents")
        ?.trigger("click");
      await flushPromises();
      expect(api.calls.map((one) => one.key)).not.toContain(`POST ${BASE}/${MISSION}/cancel`);
      dialogButton("Stop the agents")?.click();
      await flushPromises();
      expect(api.calls.map((one) => one.key)).toContain(`POST ${BASE}/${MISSION}/cancel`);
    });

    it("keeps the dialog open and says so when stopping fails", async () => {
      steerable("running", {
        [`POST ${BASE}/${MISSION}/cancel`]: {
          status: 409,
          json: { code: "not_cancellable", title: "This mission is already over" },
        },
      });
      const wrapper = await card();
      await wrapper
        .findAll("button")
        .find((one) => one.text() === "Stop the agents")
        ?.trigger("click");
      await flushPromises();
      dialogButton("Stop the agents")?.click();
      await flushPromises();
      expect(document.body.textContent).toContain("This mission is already over");
    });

    it("offers no stop to a mission that is already stopping", async () => {
      steerable("cancelling");
      expect(labels(await card())).not.toContain("Stop the agents");
    });

    it("gives a viewer the progress but no buttons", async () => {
      steerable("running");
      const mounted = await mountWithApp(AgentsCard, "/", { pentestId: PENTEST }, { user: viewer });
      await flushPromises();
      const names = mounted.wrapper.findAll("button").map((one) => one.text());
      expect(names).not.toContain("Pause the agents");
      expect(names).not.toContain("Stop the agents");
      expect(mounted.wrapper.text()).toContain("Now: Fingerprint the web server");
    });

    it("looks again when the pentest is paused or completed", async () => {
      const api = steerable("running");
      const mounted = await mountWithApp(AgentsCard, "/", {
        pentestId: PENTEST,
        pentestStatus: "running",
      });
      await flushPromises();
      const asked = () => api.calls.filter((one) => one.key === `GET ${BASE}`).length;
      const before = asked();
      await mounted.wrapper.setProps({ pentestStatus: "paused" });
      await flushPromises();
      expect(asked()).toBe(before + 1);
    });
  });
});

describe("ReviewCard", () => {
  it("counts a single test as one", async () => {
    const category = tasks.find((one) => one.kind === "category");
    const only = tasks.find((one) => one.parent_id === category?.id);
    const { wrapper } = await mountWithApp(ReviewCard, "/", {
      pentestId: PENTEST,
      category: category?.ref,
      tasks: [category, only],
      canEdit: true,
      busy: false,
    });
    expect(wrapper.text().replace(/\s+/g, " ")).toContain("from 1 test.");
  });
});
