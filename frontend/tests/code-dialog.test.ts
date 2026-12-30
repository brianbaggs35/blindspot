import { flushPromises } from "@vue/test-utils";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { CodeLocation, Friendly } from "../src/api/types";
import { VDialog } from "vuetify/components";
import CodeDialog from "../src/views/results/CodeDialog.vue";
import FriendlyPanel from "../src/views/results/FriendlyPanel.vue";
import { dialogButton, mockApi, mountWithApp } from "./helpers";
import { friendly } from "./results-fixtures";

afterEach(() => {
  vi.restoreAllMocks();
});

const EXCERPT = "/api/pentests/p-1/source/excerpt?path=app%2Fdb.py&line=12&context=4";

function withCode(location: CodeLocation): Friendly {
  const card = friendly.cards[0];
  if (card === undefined) throw new Error("no card in the fixture");
  return { ...friendly, cards: [{ ...card, location }, ...friendly.cards.slice(1)] };
}

async function panel(location: CodeLocation | null, handlers: Parameters<typeof mockApi>[0]) {
  const api = mockApi(handlers);
  const made = location === null ? friendly : withCode(location);
  const mounted = await mountWithApp(FriendlyPanel, "/", { friendly: made, pentestId: "p-1" });
  await flushPromises();
  return { ...api, ...mounted };
}

function view() {
  const button = Array.from(document.body.querySelectorAll("button")).find(
    (one) => one.textContent.trim() === "View code",
  );
  if (button === undefined) throw new Error("no View code button");
  button.click();
  return flushPromises();
}

describe("viewing the code at a finding", () => {
  it("offers it only where a tool pointed at the code", async () => {
    const without = await panel(null, {});
    expect(without.wrapper.text()).not.toContain("View code");
    const withIt = await panel({ path: "app/db.py", line: 12, end_line: null }, {});
    expect(
      withIt.wrapper.findAll("button").filter((one) => one.text() === "View code"),
    ).toHaveLength(1);
  });

  it("shows the lines around the place, the first of them numbered, with the place marked", async () => {
    const { calls } = await panel(
      { path: "app/db.py", line: 12, end_line: 13 },
      {
        [`GET ${EXCERPT}`]: {
          json: {
            path: "app/db.py",
            start: 10,
            lines: ["a = 1", "b = 2", "query(a)", "query(b)", "done"],
            hidden: false,
          },
        },
      },
    );
    await view();
    expect(calls.some((call) => call.key === `GET ${EXCERPT}`)).toBe(true);
    expect(document.body.textContent).toContain("app/db.py:12");
    const rows = Array.from(document.body.querySelectorAll(".bs-code li"));
    expect(rows.map((row) => row.textContent)).toEqual([
      "a = 1",
      "b = 2",
      "query(a)",
      "query(b)",
      "done",
    ]);
    expect(rows.map((row) => row.classList.contains("bs-marked"))).toEqual([
      false,
      false,
      true,
      true,
      false,
    ]);
    expect(document.body.querySelector(".bs-code")?.getAttribute("start")).toBe("10");
    expect(document.body.textContent).not.toContain("looked like a secret");
  });

  it("marks one line when the place is one line, and says when something was hidden", async () => {
    await panel(
      { path: "app/db.py", line: 12, end_line: null },
      {
        [`GET ${EXCERPT}`]: {
          json: { path: "app/db.py", start: 12, lines: ["key = [hidden]"], hidden: true },
        },
      },
    );
    await view();
    expect(document.body.querySelectorAll(".bs-marked")).toHaveLength(1);
    expect(document.body.textContent).toContain("Something here looked like a secret");
    dialogButton("Close")?.click();
    await flushPromises();
  });

  it("says why the code cannot be shown", async () => {
    await panel(
      { path: "app/db.py", line: 12, end_line: null },
      {
        [`GET ${EXCERPT}`]: {
          status: 404,
          json: { code: "no_source", title: "This pentest has no source code imported" },
        },
      },
    );
    await view();
    expect(document.body.textContent).toContain("This pentest has no source code imported");
    expect(document.body.querySelector(".bs-code")).toBeNull();
  });

  it("shows only the newest answer when it is opened for another place", async () => {
    const other = "/api/pentests/p-1/source/excerpt?path=app%2Fdb.py&line=40&context=4";
    const { wrapper } = await panel(
      { path: "app/db.py", line: 12, end_line: null },
      {
        [`GET ${EXCERPT}`]: () => ({
          json: { path: "app/db.py", start: 12, lines: ["old"], hidden: false },
        }),
        [`GET ${other}`]: () => ({
          json: { path: "app/db.py", start: 40, lines: ["new"], hidden: false },
        }),
      },
    );
    await view();
    expect(document.body.textContent).toContain("old");
    dialogButton("Close")?.click();
    await flushPromises();
    await wrapper.setProps({ friendly: withCode({ path: "app/db.py", line: 40, end_line: null }) });
    await view();
    expect(document.body.textContent).toContain("new");
  });
});

describe("the code dialog", () => {
  it("keeps only the newest answer when two are in flight", async () => {
    const answers: ((value: Response) => void)[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(() => new Promise<Response>((resolve) => answers.push(resolve))),
    );
    const { wrapper } = await mountWithApp(CodeDialog, "/", {
      pentestId: "p-1",
      location: { path: "a.py", line: 1, end_line: null },
      modelValue: false,
    });
    const reply = (start: number, line: string) =>
      new Response(JSON.stringify({ path: "a.py", start, lines: [line], hidden: false }), {
        headers: { "Content-Type": "application/json" },
      });
    await wrapper.setProps({ modelValue: true });
    await wrapper.setProps({ modelValue: false });
    await wrapper.setProps({ location: { path: "a.py", line: 2, end_line: null } });
    await wrapper.setProps({ modelValue: true });
    answers[1]?.(reply(2, "second"));
    await flushPromises();
    answers[0]?.(reply(1, "first"));
    await flushPromises();
    expect(document.body.textContent).toContain("second");
    expect(document.body.textContent).not.toContain("first");
    await wrapper.setProps({ modelValue: false });
    await wrapper.setProps({ modelValue: true });
    answers[2]?.(new Response("{}", { status: 500 }));
    await wrapper.setProps({ modelValue: false });
    await wrapper.setProps({ modelValue: true });
    answers[3]?.(reply(2, "again"));
    await flushPromises();
    answers[2]?.(new Response("{}", { status: 500 }));
    await flushPromises();
    expect(document.body.textContent).toContain("again");
  });

  it("closes when it is dismissed", async () => {
    mockApi({
      "GET /api/pentests/p-1/source/excerpt?path=a.py&line=1&context=4": {
        json: { path: "a.py", start: 1, lines: ["x"], hidden: false },
      },
    });
    const { wrapper } = await mountWithApp(CodeDialog, "/", {
      pentestId: "p-1",
      location: { path: "a.py", line: 1, end_line: null },
      modelValue: true,
    });
    wrapper.getComponent(VDialog).vm.$emit("update:modelValue", false);
    await flushPromises();
    expect(wrapper.emitted("update:modelValue")).toEqual([[false]]);
  });
});
