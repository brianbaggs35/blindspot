import { flushPromises } from "@vue/test-utils";
import { afterEach, describe, expect, it, vi } from "vitest";
import { budgetSentence, count, dayLabel, exportLink, latency, rate, tokensOf } from "../src/usage";
import UsageView from "../src/views/UsageView.vue";
import { mockApi, mountWithApp, viewer } from "./helpers";
import { busy, empty, none } from "../e2e/data/usage";

// The page's words with its line breaks and runs of spaces made single spaces.
function flat(wrapper: { text: () => string }): string {
  return wrapper.text().replace(/\s+/g, " ");
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("the words and numbers", () => {
  it("formats counts, shares, times and days", () => {
    expect(count(1234567)).toBe("1,234,567");
    expect(rate(0.356)).toBe("36%");
    expect(rate(null)).toBe("—");
    expect(latency(450)).toBe("450 ms");
    expect(latency(1840)).toBe("1.8 s");
    expect(dayLabel("2026-11-29")).toBe("Nov 29");
    expect(tokensOf({ ...none, input_tokens: 1, output_tokens: 2, thinking_tokens: 3 })).toBe(6);
    expect(exportLink(30)).toBe("/api/usage/export?days=30");
  });

  it("says where a budget stands in each case", () => {
    const base = busy.budgets[1];
    if (base === undefined) throw new Error("fixture");
    expect(budgetSentence({ ...base, state: "over", hard_stop: true })).toContain("are stopped");
    expect(budgetSentence({ ...base, state: "over", hard_stop: false })).toContain(
      "the hard stop is off",
    );
    expect(budgetSentence({ ...base, state: "warning", hard_stop: true })).toContain(
      "stop at 100%",
    );
    expect(budgetSentence({ ...base, state: "warning", hard_stop: false })).toBe(
      "Anthropic has used 85% of its monthly budget.",
    );
  });
});

describe("the usage page with nothing yet", () => {
  it("says so in every part and still has a heading", async () => {
    const { calls } = mockApi({ "GET /api/usage?days=30": { json: empty } });
    const { wrapper } = await mountWithApp(UsageView);
    await flushPromises();
    expect(calls).toHaveLength(1);
    expect(wrapper.get("h1").text()).toBe("AI usage");
    expect(wrapper.get("[data-test=kpi-cost]").text()).toBe("$0.00");
    expect(wrapper.get("[data-test=kpi-calls]").text()).toBe("0");
    expect(wrapper.get("[data-test=kpi-cache]").text()).toBe("—");
    expect(wrapper.get("[data-test=chart-empty]").text()).toContain("Nothing was spent");
    expect(wrapper.get("[data-test=no-budgets]").text()).toContain(
      "No provider has a monthly budget",
    );
    expect(flat(wrapper)).toContain("No model calls in this range.");
  });
});

describe("the usage page with a busy month", () => {
  async function open() {
    mockApi({ "GET /api/usage?days=30": { json: busy } });
    const mounted = await mountWithApp(UsageView);
    await flushPromises();
    return mounted;
  }

  it("shows the four numbers", async () => {
    const { wrapper } = await open();
    expect(wrapper.get("[data-test=kpi-cost]").text()).toBe("$3.50");
    expect(flat(wrapper)).toContain("2 calls have no known price");
    expect(wrapper.get("[data-test=kpi-calls]").text()).toBe("10");
    expect(wrapper.get("[data-test=kpi-tokens]").text()).toBe("6,750");
    expect(flat(wrapper)).toContain("5,000 in · 1,500 out · 250 thinking");
    expect(wrapper.get("[data-test=kpi-cache]").text()).toBe("35%");
    expect(flat(wrapper)).toContain("3,000 tokens read from the cache · 1.8 s average per call");
  });

  it("says a single unpriced call and leaves out thinking when there was none", async () => {
    mockApi({
      "GET /api/usage?days=30": {
        json: { ...busy, totals: { ...busy.totals, unpriced_calls: 1, thinking_tokens: 0 } },
      },
    });
    const { wrapper } = await mountWithApp(UsageView);
    await flushPromises();
    expect(flat(wrapper)).toContain("1 call has no known price");
    expect(flat(wrapper)).not.toContain("thinking");
  });

  it("draws a bar per day and writes each day for a screen reader", async () => {
    const { wrapper } = await open();
    const bars = wrapper.findAll(".bs-chart li");
    expect(bars).toHaveLength(3);
    expect(bars[0]?.text()).toBe("Nov 27: $0.00, 0 calls");
    expect(bars[1]?.text()).toBe("Nov 28: $0.01, 1 call");
    expect(bars[2]?.text()).toBe("Nov 29: $3.49, 9 calls");
    const heights = bars.map((one) => one.get(".bs-chart-bar").attributes("style"));
    expect(heights[0]).toContain("height: 0%");
    expect(heights[1]).toContain("height: 2%"); // a small day is still visible
    expect(heights[2]).toContain("height: 100%");
    expect(flat(wrapper)).toContain("the tallest is $3.49");
  });

  it("lists each budget with its state in words and alerts on the ones that are close or over", async () => {
    const { wrapper } = await open();
    const list = wrapper.get("[aria-label='Provider budgets']").text();
    expect(list).toContain("OpenAI");
    expect(list).toContain("$2.00 of $10.00 · Within budget");
    expect(list).toContain("Close to the limit");
    expect(list).toContain("$1.50 of $1.00 · Over budget");
    expect(wrapper.findAll("[data-test=budget-alert-warning]")).toHaveLength(2);
    expect(wrapper.findAll("[data-test=budget-alert-over]")).toHaveLength(2);
    expect(flat(wrapper)).toContain(
      "Local has used 150% of its monthly budget, so calls to it are stopped.",
    );
    expect(flat(wrapper)).toContain("Spendy has used 150% of its monthly budget. It carries on");
    expect(flat(wrapper)).toContain(
      "Anthropic has used 85% of its monthly budget. Calls to it stop at 100%.",
    );
    expect(wrapper.find("a[href='/ai-providers']").exists()).toBe(true);
  });

  it("breaks the figures down by provider first and then by whatever is picked", async () => {
    const { wrapper } = await open();
    const table = () => flat(wrapper.get("table"));
    expect(wrapper.get("table").attributes("aria-label")).toBe("Usage by provider");
    expect(table()).toContain("OpenAI");
    expect(table()).toContain("$1.25 (+1 unpriced)");
    expect(table()).toContain("40%");
    const pick = async (title: string) => {
      const button = wrapper.findAll("button").find((one) => one.text() === title);
      await button?.trigger("click");
      await flushPromises();
    };
    await pick("Model");
    expect(table()).toContain("gpt-5");
    await pick("Agent");
    expect(table()).toContain("No agent");
    expect(table()).toContain("—"); // recon has no cache figure
    await pick("Pentest");
    expect(table()).toContain("Acme web app");
    await pick("Day");
    // Only days that had calls, newest first.
    expect(wrapper.get("table").attributes("aria-label")).toBe("Usage by day");
    const rows = wrapper.findAll("tbody tr").map((one) => one.text());
    expect(rows).toHaveLength(2);
    expect(rows[0]).toContain("Nov 29");
    expect(rows[1]).toContain("Nov 28");
  });
});

describe("the range and the export", () => {
  it("asks again for another range", async () => {
    const { calls } = mockApi({
      "GET /api/usage?days=30": { json: busy },
      "GET /api/usage?days=7": { json: empty },
    });
    const { wrapper } = await mountWithApp(UsageView);
    await flushPromises();
    await wrapper
      .findAll("button")
      .find((one) => one.text() === "7 days")
      ?.trigger("click");
    await flushPromises();
    expect(calls.map((one) => one.key)).toEqual([
      "GET /api/usage?days=30",
      "GET /api/usage?days=7",
    ]);
    expect(wrapper.get("[data-test=kpi-calls]").text()).toBe("0");
    expect(wrapper.get("a[download]").attributes("href")).toBe("/api/usage/export?days=7");
  });

  it("gives an administrator a download and a viewer none", async () => {
    mockApi({ "GET /api/usage?days=30": { json: busy } });
    const first = await mountWithApp(UsageView);
    await flushPromises();
    expect(first.wrapper.get("a[download]").text()).toContain("Export CSV");
    const second = await mountWithApp(UsageView, "/", {}, { user: viewer });
    await flushPromises();
    expect(second.wrapper.find("a[download]").exists()).toBe(false);
  });
});

describe("when the request goes wrong", () => {
  it("shows an error with a way to try again", async () => {
    let fail = true;
    const { calls } = mockApi({
      "GET /api/usage?days=30": () =>
        fail ? { status: 500, json: { detail: "The database is down." } } : { json: empty },
    });
    const { wrapper } = await mountWithApp(UsageView);
    await flushPromises();
    expect(flat(wrapper)).toContain("The usage could not be loaded");
    fail = false;
    await wrapper
      .findAll("button")
      .find((one) => one.text() === "Try again")
      ?.trigger("click");
    await flushPromises();
    expect(calls).toHaveLength(2);
    expect(wrapper.get("[data-test=kpi-calls]").text()).toBe("0");
  });

  it("keeps what it shows and says so when a later range fails", async () => {
    mockApi({
      "GET /api/usage?days=30": { json: busy },
      "GET /api/usage?days=90": { status: 500, json: { detail: "Too slow." } },
    });
    const { wrapper } = await mountWithApp(UsageView);
    await flushPromises();
    await wrapper
      .findAll("button")
      .find((one) => one.text() === "90 days")
      ?.trigger("click");
    await flushPromises();
    expect(wrapper.get("[role=alert]").text()).toContain("The last refresh failed");
    expect(wrapper.get("[data-test=kpi-calls]").text()).toBe("10");
  });

  it("drops an answer that a newer request has overtaken, and one that comes after leaving", async () => {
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
    const reply = (body: unknown) =>
      new Response(JSON.stringify(body), { headers: { "Content-Type": "application/json" } });
    const { wrapper } = await mountWithApp(UsageView);
    await wrapper
      .findAll("button")
      .find((one) => one.text() === "7 days")
      ?.trigger("click");
    await flushPromises();
    expect(answers).toHaveLength(2);
    answers[1]?.(reply(busy));
    await flushPromises();
    answers[0]?.(reply(empty)); // the 30-day answer, late
    await flushPromises();
    expect(wrapper.get("[data-test=kpi-calls]").text()).toBe("10");
    await wrapper
      .findAll("button")
      .find((one) => one.text() === "90 days")
      ?.trigger("click");
    await flushPromises();
    wrapper.unmount();
    rejects[2]?.(new Error("late failure"));
    await flushPromises();
  });
});
