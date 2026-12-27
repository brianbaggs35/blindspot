// The form of a custom tool, and how it turns into the definition the API stores and back.

import type {
  ToolCategory,
  ToolManifest,
  ToolParam,
  ToolParamType,
  ToolRisk,
  ToolWhen,
} from "./api/types";

export const PARAM_TYPES: readonly { value: ToolParamType; title: string }[] = [
  { value: "target", title: "Target (address to test, checked against the scope)" },
  { value: "string", title: "Text" },
  { value: "integer", title: "Whole number" },
  { value: "boolean", title: "Yes or no" },
  { value: "enum", title: "One of a list" },
  { value: "ports", title: "Ports" },
  { value: "file", title: "File in the tool's data folder" },
  { value: "source", title: "Place in the imported source code" },
];

export const RISK_HELP: Record<ToolRisk, string> = {
  passive: "Only reads.",
  active: "Sends requests the target did not expect.",
  intrusive: "Can change data or disturb the service.",
  destructive: "Can destroy data or take the service down. Off unless a pentest turns it on.",
};

/** Types whose values can be given as a list. */
const LISTABLE: ReadonlySet<ToolParamType> = new Set([
  "string",
  "enum",
  "target",
  "file",
  "source",
]);
export const canBeList = (type: ToolParamType): boolean => LISTABLE.has(type);

/** The most arguments one "only when" group holds. */
const GROUP_SIZE = 10;
const DEFAULT_PATTERN = String.raw`([0-9]+(?:\.[0-9]+)+)`;

export interface ParamRow {
  key: number;
  name: string;
  type: ToolParamType;
  description: string;
  required: boolean;
  many: boolean;
  fallback: string;
  values: string;
  /** Kept as they were: the form does not edit these limits. */
  kept: Partial<ToolParam>;
}

export interface ArgRow {
  key: number;
  text: string;
  /** The parameter that has to be set for this argument, or null for always. */
  when: string | null;
  equals: string;
}

export type ToolSource = "docker" | "local";

export interface ToolDraft {
  id: string;
  name: string;
  category: ToolCategory;
  risk: ToolRisk;
  explain: string;
  could_go_wrong: string;
  homepage: string;
  source: ToolSource;
  /** The image as a person names it, and the pinned reference it was found to be. */
  image_name: string;
  image: string;
  program: string;
  params: ParamRow[];
  args: ArgRow[];
  version: boolean;
  version_args: string;
  version_pattern: string;
  timeout_s: string;
  max_output_mb: string;
  memory_mb: string;
  ok_exit_codes: string;
  parsers: string[];
}

let rows = 0;
const nextKey = (): number => ++rows;

export function newParam(name = "", type: ToolParamType = "string"): ParamRow {
  return {
    key: nextKey(),
    name,
    type,
    description: "",
    required: false,
    many: false,
    fallback: "",
    values: "",
    kept: {},
  };
}

export function newArg(text = "", when: string | null = null, equals = ""): ArgRow {
  return { key: nextKey(), text, when, equals };
}

export function blankDraft(): ToolDraft {
  return {
    id: "",
    name: "",
    category: "other",
    risk: "active",
    explain: "",
    could_go_wrong: "",
    homepage: "",
    source: "docker",
    image_name: "",
    image: "",
    program: "",
    params: [{ ...newParam("target", "target"), required: true }],
    args: [newArg("{target}")],
    version: false,
    version_args: "--version",
    version_pattern: DEFAULT_PATTERN,
    timeout_s: "600",
    max_output_mb: "10",
    memory_mb: "",
    ok_exit_codes: "0",
    parsers: [],
  };
}

/** The id a new tool gets from its name: `x.` and the letters and numbers of the name. */
export function idFor(name: string): string {
  const slug = name
    .toLowerCase()
    .replace(/[^a-z0-9]/g, "")
    .slice(0, 30);
  return slug === "" ? "" : `x.${slug}`;
}

const text = (value: string | number | boolean | null): string =>
  value === null ? "" : String(value);

function paramRows(params: Record<string, ToolParam>): ParamRow[] {
  return Object.entries(params).map(([name, param]) => ({
    ...newParam(name, param.type),
    description: param.description ?? "",
    required: param.required,
    many: param.many,
    fallback: text(param.default),
    values: (param.values ?? []).join(", "),
    kept: {
      max_items: param.max_items,
      minimum: param.minimum,
      maximum: param.maximum,
      pattern: param.pattern,
      max_length: param.max_length,
    },
  }));
}

function argRows(argv: readonly (string | ToolWhen)[]): ArgRow[] {
  return argv.flatMap((item) =>
    typeof item === "string"
      ? [newArg(item)]
      : item.args.map((one) => newArg(one, item.when, text(item.equals))),
  );
}

export function draftOfTool(manifest: ToolManifest): ToolDraft {
  return {
    id: manifest.id,
    name: manifest.name,
    category: manifest.category,
    risk: manifest.risk,
    explain: manifest.explain,
    could_go_wrong: manifest.could_go_wrong,
    homepage: manifest.homepage ?? "",
    source: manifest.image === null ? "local" : "docker",
    image_name: manifest.image ?? "",
    image: manifest.image ?? "",
    program: manifest.binary ?? "",
    params: paramRows(manifest.params),
    args: argRows(manifest.argv),
    version: manifest.version !== null,
    version_args: (manifest.version?.args ?? ["--version"]).join("\n"),
    version_pattern: manifest.version?.pattern ?? DEFAULT_PATTERN,
    timeout_s: String(manifest.timeout_s),
    max_output_mb: String(manifest.max_output_mb),
    memory_mb: text(manifest.memory_mb),
    ok_exit_codes: manifest.ok_exit_codes.join(", "),
    parsers: [...manifest.parsers],
  };
}

const lines = (value: string): string[] =>
  value
    .split("\n")
    .map((one) => one.trim())
    .filter((one) => one !== "");

const commaList = (value: string): string[] =>
  value
    .split(",")
    .map((one) => one.trim())
    .filter((one) => one !== "");

/** A typed value in the kind the parameter is: a number, yes or no, or text. */
function typed(type: ToolParamType, value: string): string | number | boolean | null {
  const trimmed = value.trim();
  if (trimmed === "") return null;
  if (type === "integer") return Number(trimmed);
  if (type === "boolean") return trimmed === "true";
  return trimmed;
}

function paramOf(row: ParamRow): Record<string, unknown> {
  const many = row.many && canBeList(row.type);
  return {
    ...row.kept,
    type: row.type,
    description: row.description.trim() === "" ? null : row.description.trim(),
    required: row.required,
    many,
    default: many || row.required ? null : typed(row.type, row.fallback),
    values: row.type === "enum" ? commaList(row.values) : null,
  };
}

/** The command line: arguments under the same condition, one after another, are one group. */
function argvOf(draft: ToolDraft): (string | ToolWhen)[] {
  const types = new Map(draft.params.map((row) => [row.name.trim(), row.type]));
  const argv: (string | ToolWhen)[] = [];
  for (const row of draft.args.filter((one) => one.text.trim() !== "")) {
    const when = row.when;
    if (when === null) {
      argv.push(row.text);
      continue;
    }
    const equals = typed(types.get(when) ?? "string", row.equals);
    const last = argv.at(-1);
    if (
      typeof last === "object" &&
      last.when === when &&
      last.equals === equals &&
      last.args.length < GROUP_SIZE
    ) {
      last.args.push(row.text);
    } else {
      argv.push({ when, equals, args: [row.text] });
    }
  }
  return argv;
}

/** What to send. What the form does not show is kept from `previous`. */
export function bodyOfTool(
  draft: ToolDraft,
  previous: ToolManifest | null,
): Record<string, unknown> {
  const docker = draft.source === "docker";
  const sameImage = docker && previous?.image === draft.image;
  return {
    ...previous,
    id: draft.id.trim(),
    name: draft.name.trim(),
    category: draft.category,
    execution: "process",
    handler: null,
    risk: draft.risk,
    binary: draft.program.trim(),
    image: docker ? draft.image : null,
    image_program: sameImage ? previous.image_program : null,
    explain: draft.explain.trim(),
    could_go_wrong: draft.could_go_wrong.trim(),
    homepage: draft.homepage.trim() === "" ? null : draft.homepage.trim(),
    params: Object.fromEntries(draft.params.map((row) => [row.name.trim(), paramOf(row)])),
    argv: argvOf(draft),
    version: draft.version
      ? { args: lines(draft.version_args), pattern: draft.version_pattern }
      : null,
    timeout_s: Number(draft.timeout_s),
    max_output_mb: Number(draft.max_output_mb),
    memory_mb: draft.memory_mb.trim() === "" ? null : Number(draft.memory_mb),
    ok_exit_codes: commaList(draft.ok_exit_codes).map(Number),
    parsers: draft.parsers,
  };
}

/** What is missing before the API is asked, in words, or an empty text. The API checks the rest
 * and says exactly which field is wrong. */
export function problemOf(draft: ToolDraft): string {
  if (draft.name.trim() === "") return "Give the tool a name.";
  if (!/^x\.[a-z0-9]{1,30}$/.test(draft.id.trim())) {
    return "The id is x. followed by up to 30 lower case letters and numbers.";
  }
  if (draft.explain.trim() === "") return "Say what the tool does.";
  if (draft.could_go_wrong.trim() === "") return "Say what could go wrong when it runs.";
  if (draft.source === "docker" && draft.image_name.trim() === "") {
    return "Name the Docker image.";
  }
  if (draft.program.trim() === "") {
    return draft.source === "docker"
      ? "Name the program to run inside the image."
      : "Give the path of the program.";
  }
  if (draft.source === "local" && !draft.program.trim().startsWith("/")) {
    return "Give the full path of the program, starting with /.";
  }
  const names = draft.params.map((row) => row.name.trim());
  if (names.includes("") || new Set(names).size !== names.length) {
    return "Every value needs a name of its own.";
  }
  return "";
}
