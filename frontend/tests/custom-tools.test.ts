import { flushPromises, type VueWrapper } from "@vue/test-utils";
import { VDialog, VSnackbar } from "vuetify/components";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { ToolDetail, ToolImage, ToolManifest, ToolParam, ToolSetting } from "../src/api/types";
import ConfirmDialog from "../src/components/ConfirmDialog.vue";
import {
  blankDraft,
  bodyOfTool,
  draftOfTool,
  idFor,
  newArg,
  newParam,
  problemOf,
} from "../src/toolForm";
import CustomToolFormView from "../src/views/CustomToolFormView.vue";
import CustomToolView from "../src/views/CustomToolView.vue";
import CustomToolsView from "../src/views/CustomToolsView.vue";
import ToolSettingsDialog from "../src/views/tools/ToolSettingsDialog.vue";
import ToolTestDialog from "../src/views/tools/ToolTestDialog.vue";
import ArgsEditor from "../src/views/tools/custom/ArgsEditor.vue";
import ParamsEditor from "../src/views/tools/custom/ParamsEditor.vue";
import { admin, dialogButton, mockApi, mountWithApp, submitDialog, viewer } from "./helpers";
import { emitFrom, fieldNamed } from "./pentest-fixtures";
import { custom, noOverrides, toolSettings } from "./tools-fixtures";

type Handlers = Parameters<typeof mockApi>[0];

const PINNED = `docker.io/owner/tool@sha256:${"a".repeat(64)}`;

const manifest: ToolManifest = {
  id: "x.probe",
  name: "Probe",
  category: "information",
  tier: "custom",
  execution: "process",
  binary: "probe",
  handler: null,
  version: { args: ["--version"], pattern: "([0-9.]+)" },
  risk: "active",
  capabilities: [],
  params: {
    target: {
      type: "target",
      description: "The address",
      required: true,
      default: null,
      many: false,
      max_items: 50,
      values: null,
      minimum: null,
      maximum: null,
      pattern: null,
      max_length: 200,
    },
    ports: {
      type: "enum",
      description: null,
      required: false,
      default: "web",
      many: false,
      max_items: 50,
      values: ["web", "all"],
      minimum: null,
      maximum: null,
      pattern: null,
      max_length: 200,
    },
    names: {
      type: "string",
      description: null,
      required: false,
      default: null,
      many: true,
      max_items: 5,
      values: null,
      minimum: null,
      maximum: null,
      pattern: null,
      max_length: 200,
    },
  },
  argv: [
    "--to",
    "{target}",
    { when: "ports", equals: "all", args: ["-p", "-"] },
    { when: "names", equals: null, args: ["{names...}"] },
  ],
  timeout_s: 60,
  max_output_mb: 2,
  memory_mb: 256,
  env: {},
  ok_exit_codes: [0, 1],
  parsers: ["nuclei"],
  image: PINNED,
  image_program: "probe-bin",
  homepage: "https://example.com/probe",
  license: null,
  licensing_note: null,
  explain: "Looks at a target.",
  could_go_wrong: "It sends requests.",
};

const targetParam = manifest.params["target"] as ToolParam;

const local: ToolManifest = {
  ...manifest,
  image: null,
  image_program: null,
  binary: "/opt/custom-tools/probe",
  version: null,
  parsers: [],
  homepage: null,
  memory_mb: null,
  params: {},
  argv: [],
};

const detail = (changes: Partial<ToolDetail> = {}, body: ToolManifest = manifest): ToolDetail => ({
  id: body.id,
  name: body.name,
  tier: "custom",
  origin: "custom",
  execution: "process",
  risk: body.risk,
  capabilities: [],
  explain: body.explain,
  fingerprint: "0123456789abcdef",
  targets: ["target"],
  manifest: body,
  ...changes,
});

const setting = (changes: Partial<ToolSetting> = {}): ToolSetting => ({
  ...custom,
  id: "x.probe",
  name: "Probe",
  category: "information",
  explain: "Looks at a target.",
  risk: "active",
  image: PINNED,
  default_binary: "probe",
  overrides: noOverrides,
  effective: {
    mode: "docker",
    status: "ready",
    problem: "",
    fell_back: false,
    offer: null,
    path: null,
  },
  ...changes,
});

const settingsWith = (one: ToolSetting, reachable = true) =>
  toolSettings({ tools: [one], docker: { reachable, note: "", steps: [] } });

const image: ToolImage = {
  tool_id: "x.probe",
  size_mb: null,
  present: false,
  running: false,
  percent: 0,
  problem: "",
};

const button = (
  root: { findAll: (s: string) => { text: () => string; trigger: (e: string) => Promise<void> }[] },
  label: string,
) => {
  const found = root.findAll("button").find((one) => one.text() === label);
  if (found === undefined) throw new Error(`no button ${label}`);
  return found;
};

afterEach(() => {
  document.body.innerHTML = "";
  vi.useRealTimers();
});

// --- the form's translation -------------------------------------------------------------------

describe("the form of a custom tool", () => {
  it("reads a tool with no program named", () => {
    expect(draftOfTool({ ...local, binary: null }).program).toBe("");
  });

  it("reads a definition and writes it back as it was", () => {
    const body = bodyOfTool(draftOfTool(manifest), manifest);
    expect(body).toEqual(manifest);
  });

  it("writes a tool that runs in the container", () => {
    const body = bodyOfTool(draftOfTool(local), local);
    expect(body).toEqual(local);
    expect(draftOfTool(local).source).toBe("local");
    expect(draftOfTool(local).version_args).toBe("--version");
  });

  it("drops the program named inside an image when the image changes", () => {
    const draft = draftOfTool(manifest);
    draft.image = `docker.io/other/tool@sha256:${"b".repeat(64)}`;
    expect(bodyOfTool(draft, manifest)["image_program"]).toBeNull();
    draft.source = "local";
    expect(bodyOfTool(draft, manifest)).toMatchObject({ image: null, image_program: null });
  });

  it("turns typed values into the kind of each value and groups conditions", () => {
    const draft = blankDraft();
    draft.name = "Scan";
    draft.homepage = " https://example.com ";
    draft.params = [
      { ...newParam("depth", "integer"), fallback: "3" },
      { ...newParam("quiet", "boolean"), fallback: "true" },
      { ...newParam("text", "string"), description: "  words  " },
      { ...newParam("many", "file"), many: true, fallback: "ignored" },
      { ...newParam("port", "ports"), many: true, required: true },
    ];
    draft.args = [
      newArg("a", "depth", "3"),
      newArg("b", "depth", "3"),
      newArg("c", "quiet", "true"),
      newArg("d", "gone", ""),
      newArg("   "),
    ];
    const body = bodyOfTool(draft, null) as {
      params: Record<string, Record<string, unknown>>;
      argv: unknown[];
      version: unknown;
      homepage: string;
    };
    expect(body.params["depth"]?.["default"]).toBe(3);
    expect(body.params["quiet"]?.["default"]).toBe(true);
    expect(body.params["text"]).toMatchObject({ default: null, description: "words" });
    expect(body.params["many"]).toMatchObject({ many: true, default: null });
    expect(body.params["port"]).toMatchObject({ many: false, default: null });
    expect(body.argv).toEqual([
      { when: "depth", equals: 3, args: ["a", "b"] },
      { when: "quiet", equals: true, args: ["c"] },
      { when: "gone", equals: null, args: ["d"] },
    ]);
    expect(body.version).toBeNull();
    expect(body.homepage).toBe("https://example.com");
  });

  it("starts a new group when one is full", () => {
    const draft = blankDraft();
    draft.args = Array.from({ length: 11 }, () => newArg("-v", "target"));
    const argv = bodyOfTool(draft, null)["argv"] as { args: string[] }[];
    expect(argv.map((one) => one.args.length)).toEqual([10, 1]);
  });

  it("makes an id from a name", () => {
    expect(idFor("My Tool 2!")).toBe("x.mytool2");
    expect(idFor("!!")).toBe("");
  });

  it("says what is missing before asking the server", () => {
    const draft = blankDraft();
    const next = (changes: object) => Object.assign(draft, changes);
    expect(problemOf(draft)).toContain("a name");
    next({ name: "A", id: "A" });
    expect(problemOf(draft)).toContain("The id is");
    next({ id: "x.a" });
    expect(problemOf(draft)).toContain("what the tool does");
    next({ explain: "e" });
    expect(problemOf(draft)).toContain("could go wrong");
    next({ could_go_wrong: "w" });
    expect(problemOf(draft)).toContain("Name the Docker image");
    next({ image_name: "a" });
    expect(problemOf(draft)).toContain("inside the image");
    next({ source: "local" });
    expect(problemOf(draft)).toContain("path of the program");
    next({ program: "tool" });
    expect(problemOf(draft)).toContain("starting with /");
    next({ program: "/opt/tool", params: [newParam(""), newParam("a")] });
    expect(problemOf(draft)).toContain("name of its own");
    next({ params: [newParam("a"), newParam("a")] });
    expect(problemOf(draft)).toContain("name of its own");
    next({ params: [] });
    expect(problemOf(draft)).toBe("");
  });
});

// --- the list ---------------------------------------------------------------------------------

async function list(extra: Handlers = {}, user = admin, tools: ToolSetting[] = [setting()]) {
  mockApi({ "GET /api/tools/settings": { json: toolSettings({ tools }) }, ...extra });
  const mounted = await mountWithApp(CustomToolsView, "/tools/custom", {}, { user });
  await flushPromises();
  return mounted;
}

describe("the custom tools page", () => {
  it("lists only the tools that were added, with where they run", async () => {
    const builtin = toolSettings().tools[0] as ToolSetting;
    const mine = setting({ image: null, default_binary: "/opt/custom-tools/probe" });
    const { wrapper } = await list({}, admin, [builtin, mine]);
    expect(wrapper.text()).toContain("Probe");
    expect(wrapper.text()).toContain("Information gathering");
    expect(wrapper.text()).toContain("/opt/custom-tools/probe");
    expect(wrapper.text()).not.toContain("Finds open ports");
    expect(wrapper.text()).toContain("Add a tool");
  });

  it("names the image of a tool that runs in Docker", async () => {
    const { wrapper } = await list();
    expect(wrapper.text()).toContain(PINNED);
  });

  it("offers an administrator to add the first one, and a viewer nothing", async () => {
    const { wrapper, router } = await list({}, admin, []);
    expect(wrapper.text()).toContain("No custom tools yet");
    const push = vi.spyOn(router, "push");
    await button(wrapper.findComponent({ name: "StateView" }), "Add a tool").trigger("click");
    expect(push).toHaveBeenCalledWith("/tools/custom/new");
    document.body.innerHTML = "";
    const other = await list({}, viewer, []);
    expect(other.wrapper.text()).not.toContain("Add a tool to");
    expect(other.wrapper.findAll("button").map((one) => one.text())).not.toContain("Add a tool");
  });

  it("says why it could not load and tries again", async () => {
    const api = mockApi({ "GET /api/tools/settings": { status: 500, json: { title: "Broken" } } });
    const { wrapper } = await mountWithApp(CustomToolsView, "/tools/custom");
    await flushPromises();
    expect(wrapper.text()).toContain("Could not load the tools");
    api.fetchMock.mockClear();
    await button(wrapper, "Try again").trigger("click");
    await flushPromises();
    expect(api.fetchMock).toHaveBeenCalled();
  });
});

// --- the page of one tool ---------------------------------------------------------------------

interface Show {
  tool?: ToolDetail;
  tooling?: ToolSetting;
  images?: ToolImage[];
  user?: typeof admin;
  extra?: Handlers;
}

async function show({
  tool = detail(),
  tooling = setting(),
  images = [image],
  user = admin,
  extra = {},
}: Show = {}) {
  const api = mockApi({
    "GET /api/tools/x.probe": { json: tool },
    "GET /api/tools/settings": { json: settingsWith(tooling) },
    "GET /api/tools/settings/images": { json: images },
    ...extra,
  });
  const mounted = await mountWithApp(CustomToolView, "/tools/custom/x.probe", {}, { user });
  await flushPromises();
  return { ...api, ...mounted };
}

describe("the page of a custom tool", () => {
  it("shows the definition, how it runs and how to use it", async () => {
    const { wrapper } = await show();
    const text = wrapper.text().replace(/\s+/g, " ");
    expect(text).toContain("Probe");
    expect(text).toContain("Program in the image");
    expect(text).toContain(PINNED);
    expect(text).toContain("It sends requests.");
    expect(text).toContain("ends well with exit code 0 or 1");
    expect(text).toContain("Read by nuclei");
    expect(text).toContain("target, required: The address");
    expect(text).toContain("enum, default web, one of web, all");
    expect(text).toContain("string, a list");
    expect(wrapper.find("[data-test=arguments]").text()).toContain(
      "-p -  (only when ports is all)",
    );
    expect(wrapper.find("[data-test=arguments]").text()).toContain("(only when names is set)");
    expect(text).toContain("Add this one to a test's playbook");
    expect(wrapper.find("[data-test=download]").text()).toContain("Not downloaded yet.");
  });

  it("shows a local tool, a problem, the other way and what to do about it", async () => {
    const { wrapper } = await show({
      tool: detail({}, local),
      tooling: setting({
        image: null,
        effective: {
          mode: null,
          status: "binary_not_found",
          problem: "The program was not found.",
          fell_back: false,
          offer: "docker",
          path: null,
        },
        install: [{ title: "Mount it", detail: "Mount the folder.", commands: [], link: null }],
      }),
      images: [],
    });
    const text = wrapper.text().replace(/\s+/g, " ");
    expect(text).toContain("The program was not found.");
    expect(text).toContain("It would run Docker.");
    expect(text).toContain("The raw output is kept");
    expect(text).toContain("None.");
    expect(text).toContain("Mount it");
    expect(wrapper.find("[data-test=download]").exists()).toBe(false);
  });

  it("is read-only for a viewer", async () => {
    const { wrapper } = await show({ user: viewer });
    const labels = wrapper.findAll("button").map((one) => one.text());
    expect(labels).not.toContain("Edit");
    expect(labels).not.toContain("Download image");
    expect(wrapper.text()).not.toContain("Try the command");
  });

  it("shows that a bundled tool is not edited here, and why a load failed", async () => {
    const { wrapper } = await show({ tool: detail({ origin: "bundled" }) });
    expect(wrapper.text()).toContain("comes with Blindspot");
    document.body.innerHTML = "";
    const broken = await show({
      extra: { "GET /api/tools/x.probe": { status: 404, json: { title: "No such tool" } } },
    });
    expect(broken.wrapper.text()).toContain("No such tool");
    await button(broken.wrapper, "Try again").trigger("click");
    await flushPromises();
    expect(broken.calls.filter((call) => call.key === "GET /api/tools/x.probe")).toHaveLength(2);
  });

  it("has no tool setting to show when the list does not have it", async () => {
    const { wrapper } = await show({
      extra: { "GET /api/tools/settings": { json: settingsWith(setting({ id: "x.other" })) } },
    });
    expect(wrapper.text()).not.toContain("How it runs");
  });

  it("downloads the image, follows it and says when it cannot", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    let images: ToolImage[] = [image];
    let fail = false;
    const { wrapper, calls } = await show({
      extra: {
        "GET /api/tools/settings/images": () => ({ json: images }),
        "POST /api/tools/settings/x.probe/image": () =>
          fail ? { status: 409, json: { title: "Docker is not connected" } } : { json: image },
      },
    });
    images = [{ ...image, running: true, percent: 40 }];
    await button(wrapper, "Download image").trigger("click");
    await flushPromises();
    expect(wrapper.find("[data-test=download]").text()).toContain("Downloading, 40%");
    images = [{ ...image, present: true }];
    await vi.advanceTimersByTimeAsync(2000);
    await flushPromises();
    expect(wrapper.find("[data-test=download]").text()).toContain("on this machine");
    expect(calls.filter((call) => call.key === "GET /api/tools/x.probe")).toHaveLength(2);
    images = [{ ...image, problem: "No room." }];
    fail = true;
    document.body.innerHTML = "";
  });

  it("says a download could not start and shows a problem it had", async () => {
    const { wrapper } = await show({
      images: [{ ...image, problem: "No room." }],
      extra: {
        "POST /api/tools/settings/x.probe/image": {
          status: 409,
          json: { title: "Docker is not connected" },
        },
      },
    });
    expect(wrapper.find("[data-test=download]").text()).toContain("No room.");
    await button(wrapper, "Download image").trigger("click");
    await flushPromises();
    expect(wrapper.findComponent(VSnackbar).props("modelValue")).toBe(true);
    expect(document.body.textContent).toContain("Could not download it: Docker is not connected");
  });

  it("opens the settings and reloads after they are saved", async () => {
    const { wrapper, calls } = await show();
    await button(wrapper, "Settings").trigger("click");
    const dialog = wrapper.findComponent(ToolSettingsDialog);
    expect(dialog.props("modelValue")).toBe(true);
    emitFrom(dialog, "saved", setting());
    await flushPromises();
    expect(calls.filter((call) => call.key === "GET /api/tools/x.probe")).toHaveLength(2);
    expect(document.body.textContent).toContain("The settings were saved.");
    emitFrom(wrapper.findComponent(VSnackbar), "update:modelValue", false);
    emitFrom(dialog, "update:modelValue", false);
    await flushPromises();
    expect(dialog.props("modelValue")).toBe(false);
  });

  it("tests a local tool", async () => {
    const { wrapper } = await show({
      tool: detail({}, { ...local, version: manifest.version }),
      tooling: setting({
        effective: {
          mode: "local",
          status: "ready",
          problem: "",
          fell_back: false,
          offer: null,
          path: "/opt/custom-tools/probe",
        },
      }),
      extra: {
        "POST /api/tools/settings/x.probe/test": {
          json: {
            mode: "local",
            command: ["probe", "--version"],
            exit_code: 0,
            output: "1.0",
            duration_ms: 3,
            version: "1.0",
            timed_out: false,
          },
        },
      },
    });
    await button(wrapper, "Test").trigger("click");
    await flushPromises();
    expect(wrapper.findComponent(ToolTestDialog).props("result")).not.toBeNull();
    wrapper
      .findComponent(ToolTestDialog)
      .getComponent(VDialog)
      .vm.$emit("update:modelValue", false);
    await flushPromises();
    expect(wrapper.findComponent(ToolTestDialog).props("modelValue")).toBe(false);
  });

  it("says why a test could not run", async () => {
    const { wrapper } = await show({
      tool: detail({}, { ...local, version: manifest.version }),
      tooling: setting({
        effective: {
          mode: "local",
          status: "ready",
          problem: "",
          fell_back: false,
          offer: null,
          path: "/x",
        },
      }),
      extra: {
        "POST /api/tools/settings/x.probe/test": { status: 409, json: { title: "Cannot test" } },
      },
    });
    await button(wrapper, "Test").trigger("click");
    await flushPromises();
    expect(wrapper.findComponent(ToolTestDialog).props("failure")).toBe("Cannot test");
  });

  it("deletes the tool after asking and goes back to the list", async () => {
    const { wrapper, router, calls } = await show({
      extra: { "DELETE /api/tools/custom/x.probe": { status: 204 } },
    });
    const push = vi.spyOn(router, "push");
    await button(wrapper, "Delete").trigger("click");
    await flushPromises();
    expect(wrapper.findComponent(ConfirmDialog).text()).toBeDefined();
    await submitDialog();
    expect(calls.some((call) => call.key === "DELETE /api/tools/custom/x.probe")).toBe(true);
    expect(push).toHaveBeenCalledWith("/tools/custom");
  });

  it("loads another tool when the address changes", async () => {
    const { router, calls } = await show({
      extra: { "GET /api/tools/x.other": { status: 404, json: { title: "No such tool" } } },
    });
    await router.push("/tools/custom/x.other");
    await flushPromises();
    expect(calls.some((call) => call.key === "GET /api/tools/x.other")).toBe(true);
  });

  it("shows the command for typed values, or why they do not fit", async () => {
    let fail = false;
    const { wrapper, calls } = await show({
      tool: detail(
        {},
        {
          ...manifest,
          params: {
            ...manifest.params,
            depth: { ...targetParam, type: "integer", required: false },
            label: {
              ...targetParam,
              type: "string",
              description: null,
              required: false,
            },
            quiet: { ...targetParam, type: "boolean", required: false },
          },
        },
      ),
      extra: {
        "POST /api/tools/x.probe/preview": () =>
          fail
            ? { status: 422, json: { title: "Those values do not fit the tool" } }
            : { json: { argv: ["probe", "--to", "a.example.com"], targets: ["a.example.com"] } },
      },
    });
    const card = wrapper.findComponent({ name: "PreviewCard" });
    const set = async (label: string, value: string) => {
      emitFrom(fieldNamed(card, "VTextField", label), "update:modelValue", value);
      await flushPromises();
    };
    await set("target", "a.example.com");
    await set("names", "a, ,b");
    await set("depth", "2");
    await set("quiet", "true");
    await card.find("form").trigger("submit");
    await flushPromises();
    expect(wrapper.find("[data-test=command]").text()).toBe("probe --to a.example.com");
    expect(calls.find((call) => call.key === "POST /api/tools/x.probe/preview")?.body).toEqual({
      values: { target: "a.example.com", names: ["a", "b"], depth: 2, quiet: true },
    });
    fail = true;
    await card.find("form").trigger("submit");
    await flushPromises();
    expect(card.text()).toContain("Those values do not fit the tool");
  });
});

// --- the form ---------------------------------------------------------------------------------

async function form(path = "/tools/custom/new", extra: Handlers = {}) {
  const api = mockApi({
    "GET /api/tools/custom/parsers": { json: ["nuclei", "nmap_xml"] },
    ...extra,
  });
  const mounted = await mountWithApp(CustomToolFormView, path);
  await flushPromises();
  return { ...api, ...mounted };
}

type Form = Awaited<ReturnType<typeof form>>["wrapper"];

async function fill(wrapper: Form, values: Record<string, string>) {
  for (const [label, value] of Object.entries(values)) {
    const field =
      wrapper
        .findAllComponents({ name: "VTextField" })
        .find((one) => one.props("label") === label) ?? fieldNamed(wrapper, "VTextarea", label);
    emitFrom(field, "update:modelValue", value);
  }
  await flushPromises();
}

async function submit(wrapper: Form) {
  await wrapper.find("form").trigger("submit");
  await flushPromises();
}

const filled = {
  Name: "My tool",
  "What it does": "Looks.",
  "What could go wrong": "Requests.",
  Image: "owner/tool",
  "Program to run inside the image": "tool",
};

describe("adding a tool", () => {
  it("makes an id from the name until it is typed", async () => {
    const { wrapper } = await form();
    await fill(wrapper, { Name: "My Tool" });
    expect(fieldNamed(wrapper, "VTextField", "Id").props("modelValue")).toBe("x.mytool");
    await fill(wrapper, { Id: "x.own" });
    await fill(wrapper, { Name: "Other" });
    expect(fieldNamed(wrapper, "VTextField", "Id").props("modelValue")).toBe("x.own");
  });

  it("says what is missing before it sends anything", async () => {
    const { wrapper, calls } = await form();
    await submit(wrapper);
    expect(wrapper.text()).toContain("Give the tool a name.");
    expect(calls.map((call) => call.key)).toEqual(["GET /api/tools/custom/parsers"]);
  });

  it("finds the image, saves the tool, downloads the image and shows it", async () => {
    const { wrapper, router, calls } = await form("/tools/custom/new", {
      "POST /api/tools/custom/image": { json: { image: PINNED, present: false, size_mb: null } },
      "POST /api/tools/custom": { status: 201, json: detail() },
      "POST /api/tools/settings/x.probe/image": { status: 409, json: { title: "No" } },
    });
    const push = vi.spyOn(router, "push");
    await fill(wrapper, filled);
    await button(wrapper, "Find image").trigger("click");
    await flushPromises();
    expect(wrapper.find("[data-test=pinned]").text().replace(/\s+/g, " ")).toContain(
      `Pinned to ${PINNED}. Blindspot downloads it when you save.`,
    );
    await submit(wrapper);
    const posted = calls.find((call) => call.key === "POST /api/tools/custom")?.body as {
      image: string;
      id: string;
    };
    expect(posted).toMatchObject({ image: PINNED, id: "x.mytool" });
    expect(calls.filter((call) => call.key === "POST /api/tools/custom/image")).toHaveLength(1);
    expect(calls.some((call) => call.key === "POST /api/tools/settings/x.probe/image")).toBe(true);
    expect(push).toHaveBeenCalledWith("/tools/custom/x.probe");
  });

  it("finds the image on saving when it was not looked up, and stops if it cannot", async () => {
    let found = false;
    const { wrapper, calls } = await form("/tools/custom/new", {
      "POST /api/tools/custom/image": () =>
        found
          ? { json: { image: PINNED, present: true, size_mb: 5 } }
          : { status: 502, json: { title: "Docker could not find that image" } },
      "POST /api/tools/custom": { status: 201, json: detail() },
    });
    await fill(wrapper, filled);
    await submit(wrapper);
    expect(wrapper.text()).toContain("Docker could not find that image");
    expect(calls.some((call) => call.key === "POST /api/tools/custom")).toBe(false);
    found = true;
    await submit(wrapper);
    expect(calls.some((call) => call.key === "POST /api/tools/custom")).toBe(true);
    expect(calls.some((call) => call.key.endsWith("/x.probe/image"))).toBe(false);
  });

  it("saves a local program with no image, and shows what the server refused", async () => {
    const { wrapper, calls } = await form("/tools/custom/new", {
      "POST /api/tools/custom": {
        status: 422,
        json: { title: "That tool definition is not valid" },
      },
    });
    await fill(wrapper, filled);
    emitFrom(wrapper.findComponent({ name: "VRadioGroup" }), "update:modelValue", "local");
    await flushPromises();
    await fill(wrapper, { "Path of the program": "/opt/custom-tools/tool" });
    await submit(wrapper);
    expect(wrapper.text()).toContain("That tool definition is not valid");
    expect(calls.find((call) => call.key === "POST /api/tools/custom")?.body).toMatchObject({
      binary: "/opt/custom-tools/tool",
      image: null,
    });
  });

  it("shows the fields of a version check and the values and arguments", async () => {
    const { wrapper } = await form();
    emitFrom(
      fieldNamed(wrapper, "VSwitch", "Check the version of the program (used by Test)"),
      "update:modelValue",
      true,
    );
    await flushPromises();
    await fill(wrapper, {
      "Pattern with one group": "v([0-9]+)",
      "Arguments, one to a line": "-v",
    });
    await fill(wrapper, {
      "Timeout (seconds)": "30",
      "Output cap (MB)": "3",
      "Memory in MB (optional)": "128",
      "Exit codes that mean it worked": "0, 2",
      "Homepage (optional, https://)": "https://x.example",
    });
    emitFrom(fieldNamed(wrapper, "VSelect", "Read its output as (optional)"), "update:modelValue", [
      "nuclei",
    ]);
    emitFrom(
      fieldNamed(wrapper, "VSelect", "Category it is for"),
      "update:modelValue",
      "injection",
    );
    emitFrom(fieldNamed(wrapper, "VSelect", "Most it can do"), "update:modelValue", "passive");
    await flushPromises();
    expect(wrapper.text()).toContain("Only reads.");
    expect(wrapper.findComponent(ParamsEditor).text()).toContain("Value 1");
    emitFrom(wrapper.findComponent(ParamsEditor), "update:modelValue", []);
    emitFrom(wrapper.findComponent(ArgsEditor), "update:modelValue", []);
    await flushPromises();
    expect(wrapper.findComponent(ParamsEditor).text()).not.toContain("Value 1");
    expect(wrapper.findComponent(ArgsEditor).text()).toContain("Add an argument");
  });

  it("edits a tool, keeping what the form does not show", async () => {
    const { wrapper, calls, router } = await form("/tools/custom/x.probe/edit", {
      "GET /api/tools/x.probe": { json: detail() },
      "PUT /api/tools/custom/x.probe": { json: detail() },
    });
    const push = vi.spyOn(router, "push");
    expect(fieldNamed(wrapper, "VTextField", "Id").props("disabled")).toBe(true);
    expect(wrapper.find("[data-test=pinned]").exists()).toBe(true);
    await submit(wrapper);
    expect(calls.find((call) => call.key === "PUT /api/tools/custom/x.probe")?.body).toEqual(
      manifest,
    );
    expect(push).toHaveBeenCalledWith("/tools/custom/x.probe");
  });

  it("will not edit a bundled tool, and says why loading failed", async () => {
    const { wrapper } = await form("/tools/custom/x.probe/edit", {
      "GET /api/tools/x.probe": { json: detail({ origin: "bundled" }) },
    });
    expect(wrapper.text()).toContain("Only a custom tool can be changed.");
    document.body.innerHTML = "";
    const broken = await form("/tools/custom/x.probe/edit", {
      "GET /api/tools/x.probe": { status: 404, json: { title: "No such tool" } },
    });
    expect(broken.wrapper.text()).toContain("No such tool");
    await button(broken.wrapper, "Try again").trigger("click");
    await flushPromises();
    expect(broken.calls.filter((call) => call.key === "GET /api/tools/x.probe")).toHaveLength(2);
  });

  it("starts over when the page changes from editing to adding", async () => {
    const { wrapper, router } = await form("/tools/custom/x.probe/edit", {
      "GET /api/tools/x.probe": { json: detail() },
    });
    await router.push("/tools/custom/new");
    await flushPromises();
    expect(fieldNamed(wrapper, "VTextField", "Name").props("modelValue")).toBe("");
  });
});

// --- the editors ------------------------------------------------------------------------------

describe("the values and arguments editors", () => {
  it("adds, removes and describes values by their kind", async () => {
    const rows = [
      { ...newParam("a", "boolean") },
      { ...newParam("b", "enum") },
      { ...newParam("c", "string"), many: true },
    ];
    let value = rows;
    const { wrapper } = await mountWithApp(ParamsEditor, "/", {
      modelValue: rows,
      "onUpdate:modelValue": (next: typeof rows) => {
        value = next;
        void wrapper.setProps({ modelValue: next });
      },
    });
    expect(fieldNamed(wrapper, "VSelect", "Default")).toBeDefined();
    expect(fieldNamed(wrapper, "VTextField", "Choices")).toBeDefined();
    for (const one of wrapper.findAllComponents({ name: "VTextField" })) {
      emitFrom(one, "update:modelValue", "typed");
    }
    for (const one of wrapper.findAllComponents({ name: "VSelect" })) {
      if (one.props("label") === "Default") emitFrom(one, "update:modelValue", "true");
    }
    for (const one of wrapper.findAllComponents({ name: "VCheckbox" })) {
      emitFrom(one, "update:modelValue", true);
    }
    emitFrom(
      wrapper.findAllComponents({ name: "VSelect" })[0] as VueWrapper,
      "update:modelValue",
      "integer",
    );
    await flushPromises();
    await button(wrapper, "Add a value").trigger("click");
    expect(value).toHaveLength(4);
    await wrapper.find('button[aria-label="Remove value 1"]').trigger("click");
    await flushPromises();
    expect(value).toHaveLength(3);
  });

  it("adds, moves and removes arguments, and shows the value for a condition", async () => {
    let value = [newArg("first"), newArg("second", "target", "a")];
    const { wrapper } = await mountWithApp(ArgsEditor, "/", {
      modelValue: value,
      names: ["target"],
      "onUpdate:modelValue": (next: typeof value) => {
        value = next;
        void wrapper.setProps({ modelValue: next });
      },
    });
    for (const one of wrapper.findAllComponents({ name: "VTextField" })) {
      emitFrom(one, "update:modelValue", "typed");
    }
    emitFrom(
      wrapper.findAllComponents({ name: "VSelect" })[0] as VueWrapper,
      "update:modelValue",
      "target",
    );
    await flushPromises();
    await wrapper.find('button[aria-label="Move argument 1 down"]').trigger("click");
    await flushPromises();
    await wrapper.find('button[aria-label="Move argument 2 up"]').trigger("click");
    await flushPromises();
    await button(wrapper, "Add an argument").trigger("click");
    await flushPromises();
    expect(value).toHaveLength(3);
    await wrapper.find('button[aria-label="Remove argument 3"]').trigger("click");
    await flushPromises();
    expect(value).toHaveLength(2);
  });
});

describe("ToolTestDialog", () => {
  it("explains a run that timed out, gave no output and named no version", async () => {
    const { wrapper } = await mountWithApp(ToolTestDialog, "/", {
      modelValue: true,
      name: "Probe",
      result: {
        mode: "docker",
        command: ["probe"],
        exit_code: null,
        output: "",
        duration_ms: 30000,
        version: null,
        timed_out: true,
      },
    });
    const text = document.body.textContent;
    expect(text).toContain("Docker");
    expect(text).toContain("no exit code");
    expect(text).toContain("not found in the output");
    expect(text).toContain("(nothing)");
    expect(document.body.querySelector("[role=alert]")).not.toBeNull();
    dialogButton("Close")?.click();
    await flushPromises();
    expect(wrapper.emitted("update:modelValue")).toEqual([[false]]);
  });
});
