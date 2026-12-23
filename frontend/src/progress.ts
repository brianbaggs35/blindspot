// How far a mission has got, in numbers and in words, from its tasks and tool calls. Mission
// control and the pentest page both draw this, so the two always agree.
import type { MissionStep, MissionTask } from "./api/types";
import { words } from "./missionControl";

/** A mission that still has work in it: a person may watch it, pause it or stop it. */
export const ACTIVE = ["pending", "running", "paused", "stopped", "cancelling"] as const;

export function isActive(status: string): boolean {
  return (ACTIVE as readonly string[]).includes(status);
}

/** The statuses a page keeps asking about: the mission is moving without anyone touching it. */
export function isMoving(status: string): boolean {
  return ["pending", "running", "cancelling"].includes(status);
}

export interface Progress {
  /** Tests that will run (the ones skipped from the start are not counted). */
  total: number;
  done: number;
  running: number;
  waiting: number;
  failed: number;
  findings: number;
  /** 0 to 100. */
  percent: number;
}

function findingsIn(task: MissionTask): number {
  const found = task.outcome?.["findings"];
  return Array.isArray(found) ? found.length : 0;
}

/** The counts of a mission's tests. */
export function progressOf(tasks: MissionTask[]): Progress {
  const tests = tasks.filter((one) => one.kind === "test" && one.status !== "skipped");
  const count = (...statuses: string[]) => tests.filter((one) => statuses.includes(one.status));
  const finished = count("done", "failed", "cancelled").length;
  return {
    total: tests.length,
    done: count("done").length,
    running: count("running").length,
    waiting: count("waiting").length,
    failed: count("failed").length,
    findings: tests.reduce((sum, one) => sum + findingsIn(one), 0),
    percent: tests.length === 0 ? 0 : Math.round((finished / tests.length) * 100),
  };
}

/** One tool call as a sentence: what the agent is doing, or did last. */
export function stepLine(step: MissionStep): string {
  const what = Object.keys(step.request).length > 0 ? ` (${words(step.request)})` : "";
  const why = step.note ? `: ${step.note}` : "";
  switch (step.status) {
    case "awaiting_approval":
      return `Waiting for a person to approve ${step.tool}${what}`;
    case "denied":
      return `${step.tool} was refused${why}`;
    case "done":
      return `Finished ${step.tool}${what}`;
    case "failed":
      return `${step.tool} failed${why}`;
    case "interrupted":
      return `${step.tool} was interrupted`;
    default:
      return `Running ${step.tool}${what}`;
  }
}

export interface Doing {
  task: MissionTask;
  /** The test's latest tool call, or an empty line while it is still thinking. */
  line: string;
  steps: number;
}

/** What each test that is working or waiting is doing right now. */
export function nowDoing(tasks: MissionTask[], steps: MissionStep[]): Doing[] {
  return tasks
    .filter((one) => one.kind === "test" && ["running", "waiting"].includes(one.status))
    .map((task) => {
      const own = steps.filter((one) => one.task_id === task.id);
      const latest = own.reduce<MissionStep | undefined>(
        (best, one) => (best === undefined || one.seq > best.seq ? one : best),
        undefined,
      );
      return {
        task,
        line: latest === undefined ? "Deciding what to do first" : stepLine(latest),
        steps: own.length,
      };
    });
}

/** The one line that says where the mission stands, for a person glancing at it. */
export function headline(
  status: string,
  progress: Progress,
  doing: Doing[],
  review: string | null = null,
): string {
  const of = `${String(progress.done)} of ${String(progress.total)} tests done`;
  switch (status) {
    case "paused":
      return review === null
        ? `Paused. ${of}. Nothing runs until it is resumed.`
        : `Paused. ${of}. Review ${review} to carry on.`;
    case "stopped":
      return `Stopped. ${of}. Resume it to carry on.`;
    case "cancelling":
      return `Stopping. ${of}.`;
    case "pending":
      return "Getting ready to start.";
    case "running": {
      const first = doing[0];
      return first === undefined
        ? `${of}. Choosing the next test.`
        : `${of}. Now: ${first.task.name}.`;
    }
    default:
      return `${of}.`;
  }
}
