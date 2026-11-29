// What the Agent Studio screens share: the words for where a value comes from, how a setting is
// shown, and the draft the editor works on (turned into the setting the server checks).
import type { StudioChange } from "./api/types";

export type Level = "all" | "category" | "test" | "pentest";

export const ALL_KEY = "*";

const LEVEL_TITLES = new Map<string, string>([
  ["all", "All test agents"],
  ["category", "This category"],
  ["test", "This test"],
  ["pentest", "One pentest"],
]);

export function levelTitle(level: Level): string {
  return LEVEL_TITLES.get(level) ?? level;
}

const SOURCE_WORDS = new Map<string, string>([
  ["built-in", "Built in"],
  ["methodology", "The methodology"],
  ["defaults", "The default caps"],
  ["all", "All test agents"],
  ["category", "The category"],
  ["test", "The test"],
  ["pentest", "The pentest"],
  ["role", "The test-agent role"],
  ["none", "Nothing chosen"],
]);

export function sourceWord(source: string): string {
  return SOURCE_WORDS.get(source) ?? source;
}

/** A value of a setting in words; empty and unset both read as "Not set". */
export function showValue(value: unknown): string {
  if (value === null || value === undefined || value === "") return "Not set";
  if (value === true) return "Yes";
  if (value === false) return "No";
  if (Array.isArray(value)) {
    return value.length > 0 ? value.map((one) => showValue(one)).join(", ") : "None";
  }
  if (typeof value === "string" || typeof value === "number") return String(value);
  return JSON.stringify(value);
}

/** The fields an administrator can set, as the editor holds them: a blank is "not set". */
export interface Draft {
  prompt_addition: string;
  tools: string[];
  steps_per_test: number | null;
  tokens_per_test: number | null;
  seconds_per_test: number | null;
  require_approval: boolean;
  model_ref: string | null;
  temperature: number | null;
}

export function emptyDraft(): Draft {
  return {
    prompt_addition: "",
    tools: [],
    steps_per_test: null,
    tokens_per_test: null,
    seconds_per_test: null,
    require_approval: false,
    model_ref: null,
    temperature: null,
  };
}

function numberOf(value: unknown): number | null {
  return typeof value === "number" ? value : null;
}

export function draftOf(config: Record<string, unknown>): Draft {
  return {
    prompt_addition: typeof config.prompt_addition === "string" ? config.prompt_addition : "",
    tools: Array.isArray(config.tools) ? config.tools.map(String) : [],
    steps_per_test: numberOf(config.steps_per_test),
    tokens_per_test: numberOf(config.tokens_per_test),
    seconds_per_test: numberOf(config.seconds_per_test),
    require_approval: config.require_approval === true,
    model_ref: typeof config.model_ref === "string" ? config.model_ref : null,
    temperature: numberOf(config.temperature),
  };
}

/** The setting the draft stands for. Only what is set is sent. */
export function configOf(draft: Draft): Record<string, unknown> {
  const config: Record<string, unknown> = {};
  if (draft.prompt_addition.trim() !== "") config.prompt_addition = draft.prompt_addition;
  if (draft.tools.length > 0) config.tools = draft.tools;
  if (typeof draft.steps_per_test === "number") config.steps_per_test = draft.steps_per_test;
  if (typeof draft.tokens_per_test === "number") config.tokens_per_test = draft.tokens_per_test;
  if (typeof draft.seconds_per_test === "number") config.seconds_per_test = draft.seconds_per_test;
  if (draft.require_approval) config.require_approval = true;
  if (draft.model_ref) config.model_ref = draft.model_ref;
  if (typeof draft.temperature === "number") config.temperature = draft.temperature;
  return config;
}

const FIELD_WORDS = new Map<string, string>([
  ["tools", "Tools it may ask for"],
  ["steps_per_test", "Steps for the test"],
  ["tokens_per_test", "Tokens for the test"],
  ["seconds_per_test", "Seconds for the test"],
  ["require_approval", "A person says yes to every step"],
  ["model_ref", "Model"],
  ["temperature", "Temperature"],
  ["prompt_addition", "Added instructions"],
]);

export function fieldWord(name: string): string {
  return FIELD_WORDS.get(name) ?? name;
}

/** One change in a line: what the setting was and what it would be. */
export function describeChange(change: StudioChange): string {
  return `${fieldWord(change.field)}: ${showValue(change.before)} → ${showValue(change.after)}`;
}

/** The key a level is stored under for the agent on screen. */
export function levelKey(
  level: Level,
  agent: { id: string; kind: string; category: string | null },
  pentest: string | null,
): string | null {
  if (level === "all") return ALL_KEY;
  if (level === "pentest") return pentest;
  if (level === "category") return agent.kind === "category" ? agent.id : agent.category;
  return agent.kind === "test" ? agent.id : null;
}

/** The levels that can be set for an agent: a category agent has no test of its own. */
export function levelsFor(kind: string): Level[] {
  if (kind === "test") return ["all", "category", "test", "pentest"];
  if (kind === "category") return ["all", "category", "pentest"];
  return [];
}
