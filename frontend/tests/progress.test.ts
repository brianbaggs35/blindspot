import { describe, expect, it } from "vitest";
import type { MissionStep, MissionTask } from "../src/api/types";
import { headline, isActive, isMoving, nowDoing, progressOf, stepLine } from "../src/progress";

const base = { parent_id: null, phase: 0, position: 0, summary: "", spent: {} };

function test(id: string, status: string, outcome: Record<string, unknown> | null = null) {
  return {
    ...base,
    id,
    kind: "test",
    ref: `WSTG-${id}`,
    name: `Test ${id}`,
    status,
    outcome,
  } as MissionTask;
}

function step(over: Partial<MissionStep>): MissionStep {
  return {
    id: "s",
    task_id: "a",
    seq: 1,
    status: "running",
    tool: "nmap",
    request: {},
    verdict: null,
    result_id: null,
    note: "",
    created_at: "2026-12-10T10:00:00Z",
    ...over,
  };
}

describe("which missions are watched", () => {
  it("knows a mission with work left in it", () => {
    expect(["pending", "running", "paused", "stopped", "cancelling"].every(isActive)).toBe(true);
    expect(["completed", "cancelled", "failed"].some(isActive)).toBe(false);
  });

  it("knows a mission that moves by itself", () => {
    expect(["pending", "running", "cancelling"].every(isMoving)).toBe(true);
    expect(["paused", "stopped", "completed"].some(isMoving)).toBe(false);
  });
});

describe("progressOf", () => {
  it("counts the tests that will run and what each has come to", () => {
    const tasks = [
      { ...base, id: "c", kind: "category", ref: "x", name: "X", status: "running", outcome: null },
      test("1", "done", { findings: [{}, {}] }),
      test("2", "done", { findings: "nope" }),
      test("3", "running"),
      test("4", "waiting"),
      test("5", "failed"),
      test("6", "skipped"),
      test("7", "pending"),
    ] as MissionTask[];
    expect(progressOf(tasks)).toEqual({
      total: 6,
      done: 2,
      running: 1,
      waiting: 1,
      failed: 1,
      findings: 2,
      percent: 50,
    });
  });

  it("is empty for a mission with no tests", () => {
    expect(progressOf([])).toMatchObject({ total: 0, percent: 0 });
  });
});

describe("stepLine", () => {
  it.each([
    [{ status: "running", request: { host: "a.example" } }, "Running nmap (host: a.example)"],
    [{ status: "planned" }, "Running nmap"],
    [{ status: "awaiting_approval" }, "Waiting for a person to approve nmap"],
    [{ status: "done", request: { host: "a" } }, "Finished nmap (host: a)"],
    [{ status: "denied", note: "Out of scope." }, "nmap was refused: Out of scope."],
    [{ status: "denied" }, "nmap was refused"],
    [{ status: "failed", note: "Timed out." }, "nmap failed: Timed out."],
    [{ status: "failed" }, "nmap failed"],
    [{ status: "interrupted" }, "nmap was interrupted"],
  ] as [Partial<MissionStep>, string][])("%j", (over, words) => {
    expect(stepLine(step(over))).toBe(words);
  });
});

describe("nowDoing", () => {
  it("names the latest call of each working test", () => {
    const tasks = [test("a", "running"), test("b", "waiting"), test("c", "done")];
    const steps = [
      step({ task_id: "a", seq: 1, status: "done", tool: "http_probe" }),
      step({ id: "t", task_id: "a", seq: 2, status: "running", tool: "ffuf" }),
      step({ id: "u", task_id: "a", seq: 0, status: "done", tool: "dig" }),
    ];
    const doing = nowDoing(tasks, steps);
    expect(doing.map((one) => one.task.id)).toEqual(["a", "b"]);
    expect(doing[0]).toMatchObject({ line: "Running ffuf", steps: 3 });
    expect(doing[1]).toMatchObject({ line: "Deciding what to do first", steps: 0 });
  });
});

describe("headline", () => {
  const progress = {
    total: 10,
    done: 4,
    running: 1,
    waiting: 0,
    failed: 0,
    findings: 0,
    percent: 40,
  };
  const one = [{ task: test("a", "running"), line: "Running ffuf", steps: 2 }];

  it.each([
    ["paused", [], "Paused. 4 of 10 tests done. Nothing runs until it is resumed."],
    ["stopped", [], "Stopped. 4 of 10 tests done. Resume it to carry on."],
    ["cancelling", [], "Stopping. 4 of 10 tests done."],
    ["pending", [], "Getting ready to start."],
    ["running", [], "4 of 10 tests done. Choosing the next test."],
    ["running", one, "4 of 10 tests done. Now: Test a."],
    ["completed", [], "4 of 10 tests done."],
  ] as [string, typeof one, string][])("%s", (status, doing, words) => {
    expect(headline(status, progress, doing)).toBe(words);
  });

  it("says which category to review when a mission is held for it", () => {
    expect(headline("paused", progress, [], "WSTG-INFO")).toBe(
      "Paused. 4 of 10 tests done. Review WSTG-INFO to carry on.",
    );
  });
});
