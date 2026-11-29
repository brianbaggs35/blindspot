import { flushPromises } from "@vue/test-utils";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { REFRESH_MS, percent, ratio, useDashboard } from "../src/dashboard";
import HomeView from "../src/views/HomeView.vue";
import { busy, empty } from "../e2e/data/dashboard";
import { admin, mockApi, mountWithApp, viewer } from "./helpers";

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  Object.defineProperty(document, "visibilityState", { configurable: true, value: "visible" });
});

function hide(state: "visible" | "hidden") {
  Object.defineProperty(document, "visibilityState", { configurable: true, value: state });
  document.dispatchEvent(new Event("visibilitychange"));
}

describe("the numbers", () => {
  it("rounds a share and copes with nothing to divide", () => {
    expect(percent(1, 3)).toBe(33);
    expect(percent(0, 0)).toBe(0);
  });

  it("says how many of how many", () => {
    expect(ratio(1, 1, "test")).toBe("1 of 1 test");
    expect(ratio(3, 10, "test")).toBe("3 of 10 tests");
  });
});

describe("the overview with nothing yet", () => {
  it("welcomes an administrator and leads to the first pentest", async () => {
    mockApi({ "GET /api/dashboard": { json: empty } });
    const { wrapper } = await mountWithApp(HomeView);
    await flushPromises();
    expect(wrapper.get("h1").text()).toBe("Overview");
    expect(wrapper.get("[data-test=welcome]").text()).toContain("written permission");
    expect(wrapper.text()).toContain("Create the first pentest");
    expect(wrapper.text()).toContain("Coverage shows once a pentest");
    expect(wrapper.text()).toContain("No mission is running.");
    expect(wrapper.text()).toContain("Nothing has ended yet.");
    expect(wrapper.text()).toContain("No agent is waiting for an approval.");
    expect(wrapper.text()).toContain("No AI provider is connected yet.");
    expect(wrapper.text()).toContain("Nothing needs attention.");
    expect(wrapper.text()).toContain("No findings yet.");
    expect(wrapper.text()).toContain("0 of 0 tools can run; 0 AI providers are switched on.");
  });

  it("tells a viewer to ask an administrator", async () => {
    mockApi({ "GET /api/dashboard": { json: empty } });
    const { wrapper } = await mountWithApp(HomeView, "/", {}, { user: viewer });
    await flushPromises();
    expect(wrapper.text()).toContain("Ask an administrator to create the first pentest.");
    expect(wrapper.text()).not.toContain("New pentest");
  });
});

describe("the overview with work going on", () => {
  it("shows every card from one request", async () => {
    const { calls } = mockApi({ "GET /api/dashboard": { json: busy } });
    const { wrapper } = await mountWithApp(HomeView);
    await flushPromises();
    expect(calls).toHaveLength(1);
    expect(wrapper.find("[data-test=welcome]").exists()).toBe(false);
    expect(wrapper.get("[data-test=open-total]").text()).toBe("4");
    expect(wrapper.text()).toContain("3 fixed");
    expect(wrapper.get("[data-test=coverage-overall]").text()).toBe("25%");
    expect(wrapper.text()).toContain("30 of 120 tests done across 1 pentest.");
    expect(wrapper.text()).toContain("Input validation");
    expect(wrapper.text()).toContain("sqlmap for “Test the search box”");
    expect(wrapper.text()).toContain("and 2 more.");
    expect(wrapper.get("[data-test=month-cost]").text()).toBe("$12.50");
    expect(wrapper.text()).toContain("1,234,567 tokens in 40 calls");
    expect(wrapper.text()).toContain("(2 without a known price)");
    expect(wrapper.text()).toContain("$12.50 of $10.00");
    expect(wrapper.text()).toContain("no budget");
    expect(wrapper.text()).toContain("nmap cannot run");
    expect(wrapper.text()).toContain("and 2 more on the Tools page.");
    expect(wrapper.text()).toContain("4 of 5 tools can run; 1 AI provider is switched on.");
    expect(wrapper.text()).toContain("SQL injection in search");
    expect(wrapper.text()).toContain("Acme web app · Confirmed");
    expect(wrapper.text()).toContain("not started");
    expect(wrapper.text()).toContain("mystery");
    expect(wrapper.find("a[href='/pentests']").exists()).toBe(true);
  });
});

describe("coverage over several pentests", () => {
  it("says pentests in the plural", async () => {
    mockApi({
      "GET /api/dashboard": {
        json: { ...busy, coverage: { ...busy.coverage, pentests: 2 } },
      },
    });
    const { wrapper } = await mountWithApp(HomeView);
    await flushPromises();
    expect(wrapper.text()).toContain("across 2 pentests.");
  });
});

describe("refreshing", () => {
  it("asks again while the page is visible and stops when it is left", async () => {
    const { calls } = mockApi({ "GET /api/dashboard": { json: busy } });
    const { wrapper } = await mountWithApp(HomeView);
    await flushPromises();
    await vi.advanceTimersByTimeAsync(REFRESH_MS);
    expect(calls).toHaveLength(2);
    wrapper.unmount();
    await vi.advanceTimersByTimeAsync(REFRESH_MS * 3);
    expect(calls).toHaveLength(2);
  });

  it("pauses while the tab is hidden and asks at once when it returns", async () => {
    const { calls } = mockApi({ "GET /api/dashboard": { json: busy } });
    await mountWithApp(HomeView);
    await flushPromises();
    hide("hidden");
    await vi.advanceTimersByTimeAsync(REFRESH_MS * 3);
    expect(calls).toHaveLength(1);
    hide("visible");
    await flushPromises();
    expect(calls).toHaveLength(2);
  });

  it("does not start a timer for a tab that went hidden during a request", async () => {
    const { calls } = mockApi({
      "GET /api/dashboard": () => {
        Object.defineProperty(document, "visibilityState", { configurable: true, value: "hidden" });
        return { json: busy };
      },
    });
    await mountWithApp(HomeView);
    await flushPromises();
    await vi.advanceTimersByTimeAsync(REFRESH_MS * 3);
    expect(calls).toHaveLength(1);
  });

  it("keeps what it shows and says so when a refresh fails", async () => {
    let fail = false;
    mockApi({
      "GET /api/dashboard": () =>
        fail ? { status: 500, json: { detail: "The database is down." } } : { json: busy },
    });
    const { wrapper } = await mountWithApp(HomeView);
    await flushPromises();
    fail = true;
    await vi.advanceTimersByTimeAsync(REFRESH_MS);
    await flushPromises();
    expect(wrapper.get("[data-test=open-total]").text()).toBe("4");
    expect(wrapper.get("[role=alert]").text()).toContain("The last refresh failed");
    fail = false;
    await vi.advanceTimersByTimeAsync(REFRESH_MS);
    await flushPromises();
    expect(wrapper.find("[role=alert]").exists()).toBe(false);
  });

  it("shows an error with a way to try again when the first request fails", async () => {
    let fail = true;
    const { calls } = mockApi({
      "GET /api/dashboard": () =>
        fail ? { status: 500, json: { detail: "The database is down." } } : { json: empty },
    });
    const { wrapper } = await mountWithApp(HomeView);
    await flushPromises();
    expect(wrapper.text()).toContain("The overview could not be loaded");
    fail = false;
    const retry = wrapper.findAll("button").find((one) => one.text() === "Try again");
    await retry?.trigger("click");
    await flushPromises();
    expect(calls).toHaveLength(2);
    expect(wrapper.get("h1").text()).toBe("Overview");
    expect(wrapper.find("[data-test=welcome]").exists()).toBe(true);
  });

  it("drops an answer that a newer request has overtaken", async () => {
    const answers: ((value: Response) => void)[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(() => new Promise<Response>((resolve) => answers.push(resolve))),
    );
    const { wrapper } = await mountWithApp(HomeView);
    hide("visible");
    expect(answers).toHaveLength(2);
    const reply = (body: unknown) =>
      new Response(JSON.stringify(body), { headers: { "Content-Type": "application/json" } });
    answers[1]?.(reply(busy));
    await flushPromises();
    answers[0]?.(reply(empty));
    await flushPromises();
    expect(wrapper.get("[data-test=open-total]").text()).toBe("4");
  });

  it("drops a failure that a newer request has overtaken", async () => {
    const answers: ((value: Response) => void)[] = [];
    const rejects: ((reason: Error) => void)[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(
        () =>
          new Promise<Response>((resolve, reject) => {
            answers.push(resolve);
            rejects.push(reject);
          }),
      ),
    );
    const { wrapper } = await mountWithApp(HomeView);
    hide("visible");
    answers[1]?.(
      new Response(JSON.stringify(busy), { headers: { "Content-Type": "application/json" } }),
    );
    await flushPromises();
    rejects[0]?.(new Error("late failure"));
    await flushPromises();
    expect(wrapper.find("[role=alert]").exists()).toBe(false);
    expect(wrapper.get("[data-test=open-total]").text()).toBe("4");
  });
});

describe("useDashboard on its own", () => {
  it("is exported for other pages to use", () => {
    expect(typeof useDashboard).toBe("function");
    expect(admin.role).toBe("admin");
  });
});
