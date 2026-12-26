import { flushPromises } from "@vue/test-utils";
import { afterEach, describe, expect, it, vi } from "vitest";
import { OVERALL_WORDS, REFRESH_MS, stateLook, type SystemStatus } from "../src/status";
import StatusView from "../src/views/StatusView.vue";
import { admin, mockApi, mountWithApp, viewer } from "./helpers";

const found: SystemStatus = {
  overall: "warning",
  checked_at: "2026-12-23T12:00:00Z",
  release: "0.0.5",
  uptime_seconds: 120,
  components: [
    {
      id: "api",
      name: "API server",
      state: "ok",
      summary: "Serving requests.",
      facts: [{ label: "Release", value: "0.0.5" }],
      href: null,
    },
    {
      id: "tools",
      name: "Tools",
      state: "warning",
      summary: "2 cannot run.",
      facts: [],
      href: "/tools",
    },
  ],
  versions: [{ name: "Python", version: "3.14.6" }],
};

function hide(state: "visible" | "hidden"): void {
  Object.defineProperty(document, "visibilityState", { configurable: true, value: state });
  document.dispatchEvent(new Event("visibilitychange"));
}

afterEach(() => {
  hide("visible");
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("the words for a state", () => {
  it.each([
    ["ok", "Working"],
    ["warning", "Needs attention"],
    ["down", "Not working"],
    ["off", "Off"],
  ] as const)("%s is said as %s", (state, label) => {
    expect(stateLook(state).label).toBe(label);
  });
});

describe("the status page", () => {
  it("shows every part, its facts and the versions", async () => {
    mockApi({ "GET /api/status": { json: found } });
    const { wrapper } = await mountWithApp(StatusView, "/status");
    await flushPromises();

    expect(wrapper.get("h1").text()).toBe("Status");
    expect(wrapper.get('[data-test="overall"]').text()).toBe(OVERALL_WORDS.warning);
    const api = wrapper.get('[data-test="part-api"]');
    expect(api.text()).toContain("Working");
    expect(api.get("dd").text()).toBe("0.0.5");
    expect(api.find("a").exists()).toBe(false);
    const tools = wrapper.get('[data-test="part-tools"]');
    expect(tools.text()).toContain("Needs attention");
    expect(tools.get("a").attributes("href")).toBe("/tools");
    expect(wrapper.get("tbody").text()).toContain("3.14.6");
    wrapper.unmount();
  });

  it.each([
    ["an administrator", admin, true],
    ["a viewer", viewer, false],
  ])("links %s to the certificate page only if they may open it", async (_, user, linked) => {
    const certificate = {
      id: "certificate",
      name: "HTTPS certificate",
      state: "ok",
      summary: "Valid.",
      facts: [],
      href: "/certificate",
    };
    mockApi({ "GET /api/status": { json: { ...found, components: [certificate] } } });
    const { wrapper } = await mountWithApp(StatusView, "/status", {}, { user });
    await flushPromises();
    expect(wrapper.find('[data-test="part-certificate"] a').exists()).toBe(linked);
    wrapper.unmount();
  });

  it("asks again while it is on screen, and not while it is hidden or gone", async () => {
    vi.useFakeTimers();
    const api = mockApi({ "GET /api/status": { json: found } });
    const { wrapper } = await mountWithApp(StatusView, "/status");
    await flushPromises();
    expect(api.calls).toHaveLength(1);

    await vi.advanceTimersByTimeAsync(REFRESH_MS);
    expect(api.calls).toHaveLength(2);
    hide("hidden");
    await vi.advanceTimersByTimeAsync(REFRESH_MS * 2);
    expect(api.calls).toHaveLength(2);
    hide("visible");
    await flushPromises();
    expect(api.calls).toHaveLength(3);
    wrapper.unmount();
    await vi.advanceTimersByTimeAsync(REFRESH_MS * 2);
    expect(api.calls).toHaveLength(3);
  });

  it("says so when the first check fails, and tries again", async () => {
    let broken = true;
    mockApi({
      "GET /api/status": () =>
        broken ? { status: 500, json: { title: "Broken" } } : { json: found },
    });
    const { wrapper } = await mountWithApp(StatusView, "/status");
    await flushPromises();
    expect(wrapper.text()).toContain("The status could not be loaded");

    broken = false;
    const retry = wrapper.findAll("button").find((button) => button.text() === "Try again");
    await retry?.trigger("click");
    await flushPromises();
    expect(wrapper.text()).toContain("API server");
    wrapper.unmount();
  });

  it("keeps what it showed when a later check fails", async () => {
    let broken = false;
    mockApi({
      "GET /api/status": () =>
        broken ? { status: 500, json: { title: "Broken" } } : { json: found },
    });
    const { wrapper } = await mountWithApp(StatusView, "/status");
    await flushPromises();
    broken = true;
    const check = wrapper.findAll("button").find((button) => button.text() === "Check again");
    await check?.trigger("click");
    await flushPromises();
    expect(wrapper.text()).toContain("this may be out of date: Broken");
    expect(wrapper.text()).toContain("API server");
    wrapper.unmount();
  });

  it("drops an answer that arrives after the page was left", async () => {
    let answer: (() => void) | undefined;
    const held = new Promise<Response>((resolve) => {
      answer = () => {
        resolve(new Response(JSON.stringify(found), { status: 200 }));
      };
    });
    let failing: ((error: Error) => void) | undefined;
    const fetchMock = vi
      .fn()
      .mockReturnValueOnce(held)
      .mockReturnValueOnce(
        new Promise<Response>((_resolve, reject) => {
          failing = reject;
        }),
      );
    vi.stubGlobal("fetch", fetchMock);
    const first = await mountWithApp(StatusView, "/status");
    first.wrapper.unmount();
    answer?.();
    const second = await mountWithApp(StatusView, "/status");
    second.wrapper.unmount();
    failing?.(new Error("gone"));
    await flushPromises();
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });
});
