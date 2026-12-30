import { flushPromises, type VueWrapper } from "@vue/test-utils";
import { afterEach, describe, expect, it, vi } from "vitest";
import StudioView from "../src/views/StudioView.vue";
import { overview, tree } from "./agents-fixtures";
import { closeSnackbar, dialogButton, held, mockApi, mountWithApp, viewer } from "./helpers";
import { fieldNamed } from "./pentest-fixtures";
import { summary } from "./pentest-fixtures";
import {
  AGENT,
  CONFIG,
  CONFIG_BASE,
  QUERY,
  TEST_ID,
  agent,
  commander,
  config,
  dryRun,
  playbook,
  tool,
  version,
} from "./studio-fixtures";

type Handlers = Parameters<typeof mockApi>[0];

afterEach(() => {
  vi.restoreAllMocks();
});

const START = `/agents/studio?kind=test&ref=${TEST_ID}&methodology=wstg`;

function read(root: { text: () => string }) {
  return root.text().replace(/\s+/g, " ");
}

function press(root: Pick<VueWrapper, "findAll">, label: string) {
  const found = root.findAll("button").find((one) => one.text() === label);
  if (found === undefined) throw new Error(`no ${label} button`);
  return found.trigger("click");
}

async function studio(handlers: Handlers = {}, path = START, user?: typeof viewer) {
  const api = mockApi({
    "GET /api/agents/overview?methodology=wstg": { json: overview() },
    "GET /api/pentests": { json: [summary()] },
    [`GET ${AGENT}`]: { json: agent() },
    [`GET ${CONFIG}`]: { json: config() },
    "GET /api/providers": { json: [] },
    ...handlers,
  });
  const mounted = await mountWithApp(StudioView, path, {}, user ? { user } : {});
  await flushPromises();
  return { ...api, ...mounted };
}

function buttonNamed(root: Pick<VueWrapper, "findAll">, label: string) {
  const found = root.findAll("button").find((one) => one.text() === label);
  if (found === undefined) throw new Error(`no ${label} button`);
  return found;
}

async function openTab(wrapper: Pick<VueWrapper, "findAll">, name: string) {
  const tab = wrapper.findAll("[role=tab]").find((one) => one.text() === name);
  if (tab === undefined) throw new Error(`no ${name} tab`);
  await tab.trigger("click");
  await flushPromises();
}

describe("Agent Studio: what an agent is programmed with", () => {
  it("shows the prompt, the tools, the model, the playbook and the memory of a test agent", async () => {
    const { wrapper } = await studio();
    const text = read(wrapper);
    expect(wrapper.get("h1").text()).toBe("Agent Studio");
    expect(text).toContain("Network configuration");
    expect(text).toContain("Asks a model");
    expect(text).toContain("You are a tester.");
    expect(text).toContain("Tell the client first.");
    expect(text).toContain("Nmap");
    expect(text).toContain("Asks a person first");
    expect(text).toContain("Not installed");
    expect(text).toContain("OpenAI gpt-6-luna (The test-agent role)");
    expect(text).toContain("Steps for the test12");
    expect(text).toContain("Find open ports");
    expect(text).toContain("Scan the common ports");
    expect(text).toContain("Pass: A port is open");
    expect(text).toContain("The brief");
    expect(text).toContain('"type": "object"');
    expect(text).not.toContain("reviewed by a person");
  });

  it("says a model is not chosen and that a test is reviewed by a person", async () => {
    const found = agent({
      model: { provider: null, model: null, source: "none" },
      playbook: { ...playbook, manual_review: true },
      prompts: [],
      prompt_parts: [],
      output_schema: null,
    });
    const { wrapper } = await studio({ [`GET ${AGENT}`]: { json: found } });
    const text = read(wrapper);
    expect(text).toContain("None chosen yet");
    expect(text).toContain("reviewed by a person");
    expect(text).not.toContain("What it must answer with");
  });

  it("says so when a test has no playbook and no tools of its own", async () => {
    const found = agent({ playbook: null, tools: [], prompts: [], prompt_parts: [] });
    const { wrapper } = await studio({ [`GET ${AGENT}`]: { json: found } });
    const text = read(wrapper);
    expect(text).toContain("This test has no tools of its own.");
    expect(text).not.toContain("Safe steps");
  });

  it("shows ordinary code for the commander, with nothing to change", async () => {
    const { wrapper } = await studio(
      {
        "GET /api/agents/studio/agent?kind=commander&ref=commander&methodology=wstg": {
          json: commander(),
        },
      },
      "/agents/studio?methodology=wstg",
    );
    const text = read(wrapper);
    expect(text).toContain("Ordinary code");
    expect(text).toContain("its behaviour is the program itself");
    expect(wrapper.findAll("[role=tab]").map((one) => one.text())).toEqual(["Programmed with"]);
  });

  it("shows a category agent with its settings tabs but no dry run", async () => {
    const found = agent({
      kind: "category",
      id: "WSTG-CONF",
      name: "Configuration",
      model_driven: false,
    });
    const { wrapper } = await studio(
      {
        "GET /api/agents/studio/agent?kind=category&ref=WSTG-CONF&methodology=wstg": {
          json: found,
        },
        [`GET /api/agents/studio/config/category/WSTG-CONF${QUERY}`]: {
          json: config({ level: "category", key: "WSTG-CONF" }),
        },
      },
      "/agents/studio?kind=category&ref=WSTG-CONF&methodology=wstg",
    );
    expect(wrapper.findAll("[role=tab]").map((one) => one.text())).toEqual([
      "Programmed with",
      "Settings",
      "Versions",
    ]);
  });

  it("changes the agent shown and keeps the choice in the address", async () => {
    const { wrapper, router, calls } = await studio({
      "GET /api/agents/studio/agent?kind=commander&ref=commander&methodology=wstg": {
        json: commander(),
      },
    });
    await fieldNamed(wrapper, "VAutocomplete", "Agent").setValue("commander|commander");
    await flushPromises();
    expect(calls.map((one) => one.key)).toContain(
      "GET /api/agents/studio/agent?kind=commander&ref=commander&methodology=wstg",
    );
    await vi.waitFor(() => {
      expect(router.currentRoute.value.query).toMatchObject({
        kind: "commander",
        ref: "commander",
      });
    });
  });

  it("lists the commander, every category and every test to pick from", async () => {
    const { wrapper } = await studio();
    const items = fieldNamed(wrapper, "VAutocomplete", "Agent").props("items") as {
      title: string;
    }[];
    expect(items.map((one) => one.title)).toEqual([
      "Mission Commander",
      "Configuration (category)",
      "WSTG-CONF-01 Network configuration",
      "WSTG-CONF-06 HTTP methods",
      "Authentication (category)",
      "WSTG-ATHN-02 Default credentials",
    ]);
  });

  it("loads another methodology when one is chosen", async () => {
    const { wrapper, calls } = await studio({
      "GET /api/agents/overview?methodology=house": { json: overview({ methodology_id: "house" }) },
      "GET /api/agents/studio/agent?kind=commander&ref=commander&methodology=house": {
        json: commander(),
      },
    });
    await fieldNamed(wrapper, "VSelect", "Methodology").setValue("house");
    await flushPromises();
    expect(calls.map((one) => one.key)).toContain("GET /api/agents/overview?methodology=house");
    expect(read(wrapper)).toContain("Ordinary code");
  });

  it("says so when no methodology is on", async () => {
    const { wrapper } = await studio({
      "GET /api/agents/overview?methodology=wstg": {
        json: overview({ methodology_id: null, methodologies: [], commander: null }),
      },
    });
    expect(read(wrapper)).toContain("No methodology is turned on");
  });

  it("says what failed and tries again", async () => {
    let fail = true;
    const { wrapper } = await studio({
      "GET /api/agents/overview?methodology=wstg": () =>
        fail
          ? { status: 500, json: { code: "boom", title: "The server broke" } }
          : { json: overview() },
    });
    expect(read(wrapper)).toContain("Could not load Agent Studio");
    expect(read(wrapper)).toContain("The server broke");
    fail = false;
    await press(wrapper, "Try again");
    await flushPromises();
    expect(read(wrapper)).toContain("Network configuration");
  });

  it("says the agent could not be loaded when it is not there", async () => {
    const { wrapper } = await studio({
      [`GET ${AGENT}`]: {
        status: 404,
        json: { code: "no_such_agent", title: "There is no such test agent" },
      },
    });
    expect(read(wrapper)).toContain("There is no such test agent");
  });

  it("still works when the pentests cannot be listed, and starts from the overview's methodology", async () => {
    const { wrapper } = await studio(
      {
        "GET /api/agents/overview": { json: overview() },
        "GET /api/pentests": { status: 500, json: { code: "boom", title: "No" } },
        [`GET ${AGENT}`]: { json: agent() },
      },
      `/agents/studio?kind=test&ref=${TEST_ID}`,
    );
    expect(read(wrapper)).toContain("Network configuration");
  });

  it("shows a pentest's own agent and moves to its methodology", async () => {
    const { wrapper, calls } = await studio(
      {
        "GET /api/pentests": {
          json: [summary({ id: "p-9", name: "Other", methodology_id: "house" })],
        },
        "GET /api/agents/overview?methodology=house": {
          json: overview({ methodology_id: "house" }),
        },
        "GET /api/agents/studio/agent?kind=commander&ref=commander&methodology=wstg": {
          json: commander(),
        },
        "GET /api/agents/studio/agent?kind=commander&ref=commander&methodology=house&pentest=p-9": {
          json: commander(),
        },
      },
      "/agents/studio?methodology=wstg",
    );
    await fieldNamed(wrapper, "VSelect", "Pentest (optional)").setValue("p-9");
    await flushPromises();
    expect(calls.map((one) => one.key)).toContain(
      "GET /api/agents/studio/agent?kind=commander&ref=commander&methodology=house&pentest=p-9",
    );
  });

  it("ignores a superseded overview that fails late", async () => {
    const slow = held();
    let first = true;
    const { wrapper } = await studio(
      {
        "GET /api/pentests": {
          json: [summary({ id: "p-9", name: "Other", methodology_id: "house" })],
        },
        "GET /api/agents/overview?methodology=house": () => {
          if (!first) return { json: overview({ methodology_id: "house" }) };
          first = false;
          return slow.reply;
        },
        "GET /api/agents/studio/agent?kind=commander&ref=commander&methodology=wstg": {
          json: commander(),
        },
        "GET /api/agents/studio/agent?kind=commander&ref=commander&methodology=house&pentest=p-9": {
          json: commander(),
        },
      },
      "/agents/studio?methodology=wstg",
    );
    await fieldNamed(wrapper, "VSelect", "Pentest (optional)").setValue("p-9");
    await flushPromises();
    slow.release({ status: 500, json: { code: "x", title: "Old failure" } });
    await flushPromises();
    expect(read(wrapper)).toContain("Ordinary code");
    expect(read(wrapper)).not.toContain("Old failure");
  });

  it("shows an agent as a pentest of the same methodology would run it", async () => {
    const { wrapper, calls } = await studio({
      [`GET ${AGENT}&pentest=p-1`]: { json: agent() },
    });
    await fieldNamed(wrapper, "VSelect", "Pentest (optional)").setValue("p-1");
    await flushPromises();
    expect(calls.map((one) => one.key)).toContain(`GET ${AGENT}&pentest=p-1`);
    await fieldNamed(wrapper, "VSelect", "Pentest (optional)").setValue(null);
    await flushPromises();
  });
});

describe("Agent Studio: settings", () => {
  it("shows each value with where it comes from and what is set at each level", async () => {
    const { wrapper } = await studio();
    await openTab(wrapper, "Settings");
    const text = read(wrapper);
    expect(text).toContain("What is in force");
    expect(text).toContain("Steps for the test12The default caps");
    expect(text).toContain("All test agents: version 2 is in force");
    expect(text).toContain("The category: nothing set");
    expect(text).toContain("Settings for this test");
  });

  it("reviews a change before it can be saved, then saves it as a new version", async () => {
    const { wrapper, calls } = await studio({
      [`POST ${CONFIG_BASE}/preview${QUERY}`]: {
        json: {
          allowed: true,
          problems: [],
          changes: [{ field: "steps_per_test", before: 6, after: 4 }],
        },
      },
      [`PUT ${CONFIG}`]: { json: config({ active: 3 }) },
    });
    await openTab(wrapper, "Settings");
    const save = () => buttonNamed(wrapper, "Save as a new version");
    expect(save().attributes("disabled")).toBeDefined();
    await fieldNamed(wrapper, "VTextField", "Steps for the test").setValue(4);
    await fieldNamed(wrapper, "VTextField", "Note for the version (optional)").setValue("Tighter");
    expect(save().attributes("disabled")).toBeDefined();
    await press(wrapper, "Review the change");
    await flushPromises();
    expect(read(wrapper)).toContain("Steps for the test: 6 → 4");
    expect(save().attributes("disabled")).toBeUndefined();
    await save().trigger("click");
    await wrapper.find("form").trigger("submit");
    await flushPromises();
    const put = calls.find((one) => one.key === `PUT ${CONFIG}`);
    expect(put?.body).toEqual({ config: { steps_per_test: 4 }, note: "Tighter" });
    expect(document.body.textContent).toContain("The setting was saved as a new version.");
  });

  it("sends every setting that was filled in, and only those", async () => {
    const provider = { id: "pr-1", name: "OpenAI", enabled: true };
    const { wrapper, calls } = await studio({
      "GET /api/providers": { json: [provider] },
      "GET /api/providers/pr-1/models": {
        json: [{ id: "m-1", display_name: "Luna", enabled: true }],
      },
      [`POST ${CONFIG_BASE}/preview${QUERY}`]: {
        json: { allowed: true, problems: [], changes: [] },
      },
    });
    await openTab(wrapper, "Settings");
    await fieldNamed(wrapper, "VSelect", "Tools it may ask for").setValue(["c.nmap"]);
    await fieldNamed(wrapper, "VTextField", "Tokens for the test").setValue(5000);
    await fieldNamed(wrapper, "VTextField", "Seconds for the test").setValue(60);
    await fieldNamed(wrapper, "VSelect", "Model").setValue("m-1");
    await fieldNamed(wrapper, "VTextField", "Temperature").setValue(0.2);
    await fieldNamed(wrapper, "VSwitch", "A person says yes to every step").setValue(true);
    await fieldNamed(wrapper, "VTextarea", "Added instructions").setValue("Be brief.");
    await press(wrapper, "Review the change");
    await flushPromises();
    expect(calls.find((one) => one.key.startsWith("POST"))?.body).toEqual({
      config: {
        prompt_addition: "Be brief.",
        tools: ["c.nmap"],
        steps_per_test: 6,
        tokens_per_test: 5000,
        seconds_per_test: 60,
        require_approval: true,
        model_ref: "m-1",
        temperature: 0.2,
      },
    });
  });

  it("will not save a change that was edited after it was reviewed", async () => {
    const { wrapper } = await studio({
      [`POST ${CONFIG_BASE}/preview${QUERY}`]: {
        json: { allowed: true, problems: [], changes: [] },
      },
    });
    await openTab(wrapper, "Settings");
    await fieldNamed(wrapper, "VTextField", "Steps for the test").setValue(4);
    await press(wrapper, "Review the change");
    await flushPromises();
    expect(read(wrapper)).toContain("Nothing would change.");
    await fieldNamed(wrapper, "VTextField", "Steps for the test").setValue(5);
    expect(buttonNamed(wrapper, "Save as a new version").attributes("disabled")).toBeDefined();
    expect(read(wrapper)).not.toContain("Nothing would change.");
  });

  it("says why a change would be refused and does not let it be saved", async () => {
    const { wrapper } = await studio({
      [`POST ${CONFIG_BASE}/preview${QUERY}`]: {
        json: {
          allowed: false,
          problems: [{ code: "would_widen", field: "tools", message: "That would add a tool." }],
          changes: [],
        },
      },
    });
    await openTab(wrapper, "Settings");
    await fieldNamed(wrapper, "VTextField", "Steps for the test").setValue(9);
    await press(wrapper, "Review the change");
    await flushPromises();
    expect(read(wrapper)).toContain("That would add a tool.");
    expect(buttonNamed(wrapper, "Save as a new version").attributes("disabled")).toBeDefined();
  });

  it("says what failed when a review or a save fails", async () => {
    const { wrapper } = await studio({
      [`POST ${CONFIG_BASE}/preview${QUERY}`]: () => ({
        status: 500,
        json: { code: "boom", title: "Review failed" },
      }),
    });
    await openTab(wrapper, "Settings");
    await fieldNamed(wrapper, "VTextField", "Steps for the test").setValue(9);
    await press(wrapper, "Review the change");
    await flushPromises();
    expect(read(wrapper)).toContain("Review failed");
  });

  it("shows a refused save in words", async () => {
    const { wrapper } = await studio({
      [`POST ${CONFIG_BASE}/preview${QUERY}`]: {
        json: { allowed: true, problems: [], changes: [] },
      },
      [`PUT ${CONFIG}`]: {
        status: 403,
        json: { code: "would_widen", title: "That would give the agent more than it may have" },
      },
    });
    await openTab(wrapper, "Settings");
    await fieldNamed(wrapper, "VTextField", "Steps for the test").setValue(9);
    await press(wrapper, "Review the change");
    await flushPromises();
    await wrapper.find("form").trigger("submit");
    await flushPromises();
    expect(read(wrapper)).toContain("That would give the agent more than it may have");
  });

  it("lists the models that are on, and says when they cannot be listed", async () => {
    const provider = { id: "pr-1", name: "OpenAI", enabled: true };
    const off = { id: "pr-2", name: "Off", enabled: false };
    const { wrapper } = await studio({
      "GET /api/providers": { json: [provider, off] },
      "GET /api/providers/pr-1/models": {
        json: [
          { id: "m-1", display_name: "Luna", enabled: true },
          { id: "m-2", display_name: "Old", enabled: false },
        ],
      },
    });
    await openTab(wrapper, "Settings");
    expect(fieldNamed(wrapper, "VSelect", "Model").props("items")).toEqual([
      { title: "OpenAI Luna", value: "m-1" },
    ]);
    const broken = await studio({
      "GET /api/providers": { status: 500, json: { code: "boom", title: "No" } },
    });
    await openTab(broken.wrapper, "Settings");
    expect(read(broken.wrapper)).toContain("The models could not be listed");
  });

  it("offers the tools the level above allows, or the agent's own when nothing narrows them", async () => {
    const { wrapper } = await studio({
      [`GET ${CONFIG}`]: { json: config({ parent_tools: null }) },
    });
    await openTab(wrapper, "Settings");
    expect(fieldNamed(wrapper, "VSelect", "Tools it may ask for").props("items")).toEqual([
      "c.nmap",
      "b.http",
    ]);
  });

  it("changes the level, and needs a pentest for the pentest level", async () => {
    const { wrapper, calls } = await studio({
      "GET /api/agents/studio/config/all/*?methodology=wstg": {
        json: config({ level: "all", key: "*", label: "All test agents" }),
      },
    });
    await openTab(wrapper, "Settings");
    const level = fieldNamed(wrapper, "VSelect", "Level");
    const items = level.props("items") as { value: string; props: { disabled: boolean } }[];
    expect(items.find((one) => one.value === "pentest")?.props.disabled).toBe(true);
    await level.setValue("all");
    await flushPromises();
    expect(calls.map((one) => one.key)).toContain(
      "GET /api/agents/studio/config/all/*?methodology=wstg",
    );
    expect(read(wrapper)).toContain("Settings for all test agents");
  });

  it("says when a level cannot be read", async () => {
    const { wrapper } = await studio({
      [`GET ${CONFIG}`]: { status: 500, json: { code: "boom", title: "No levels today" } },
    });
    await openTab(wrapper, "Settings");
    expect(read(wrapper)).toContain("No levels today");
  });

  it("is read-only for someone who is not an administrator", async () => {
    const { wrapper } = await studio({}, START, viewer);
    await openTab(wrapper, "Settings");
    expect(read(wrapper)).toContain("Only an administrator can change these.");
    expect(wrapper.findAll("button").map((one) => one.text())).not.toContain("Review the change");
    await openTab(wrapper, "Versions");
    expect(wrapper.text()).not.toContain("Roll back to version");
  });
});

describe("Agent Studio: versions", () => {
  it("lists every version, newest first, and says which is in force", async () => {
    const { wrapper } = await studio({
      [`GET ${CONFIG}`]: {
        json: config({
          versions: [
            version({ version: 3, active: true, rolled_back_from: 1, note: "Back" }),
            version({ version: 2, created_at: null, created_by: null, note: "" }),
            version({ version: 1 }),
          ],
        }),
      },
    });
    await openTab(wrapper, "Versions");
    const text = read(wrapper);
    expect(text).toContain("Version 3 In force Copy of version 1");
    expect(text).toContain("by Ada Admin · First");
    expect(text).toContain("Roll back to version 2");
    expect(text).not.toContain("Roll back to version 3");
  });

  it("says nothing has been set yet", async () => {
    const { wrapper } = await studio({
      [`GET ${CONFIG}`]: { json: config({ versions: [], active: null, config: {} }) },
    });
    await openTab(wrapper, "Versions");
    expect(read(wrapper)).toContain("Nothing has been set at this level yet.");
  });

  it("compares two versions, and says when they are the same", async () => {
    const compare = `GET ${CONFIG_BASE}/compare?methodology=wstg&older=1&newer=2`;
    const { wrapper } = await studio({
      [compare]: { json: [{ field: "steps_per_test", before: 8, after: 6 }] },
      [`GET ${CONFIG_BASE}/compare?methodology=wstg&older=2&newer=2`]: { json: [] },
    });
    await openTab(wrapper, "Versions");
    await fieldNamed(wrapper, "VSelect", "From").setValue(1);
    await flushPromises();
    expect(read(wrapper)).not.toContain("Steps for the test: 8");
    await fieldNamed(wrapper, "VSelect", "To").setValue(2);
    await flushPromises();
    expect(read(wrapper)).toContain("Steps for the test: 8 → 6");
    await fieldNamed(wrapper, "VSelect", "From").setValue(2);
    await flushPromises();
    expect(read(wrapper)).toContain("These two are the same.");
  });

  it("says when two versions cannot be compared", async () => {
    const { wrapper } = await studio({
      [`GET ${CONFIG_BASE}/compare?methodology=wstg&older=0&newer=1`]: {
        status: 404,
        json: { code: "no_such_version", title: "There is no such version" },
      },
    });
    await openTab(wrapper, "Versions");
    await fieldNamed(wrapper, "VSelect", "From").setValue(0);
    await fieldNamed(wrapper, "VSelect", "To").setValue(1);
    await flushPromises();
    expect(read(wrapper)).toContain("There is no such version");
  });

  it("rolls back after asking, as a new version", async () => {
    const { wrapper, calls } = await studio({
      [`POST ${CONFIG_BASE}/rollback${QUERY}`]: { json: config({ active: 3 }) },
    });
    await openTab(wrapper, "Versions");
    await press(wrapper, "Roll back to version 1");
    await flushPromises();
    expect(document.body.textContent).toContain("added again as the newest version");
    dialogButton("Roll back")?.click();
    await flushPromises();
    const sent = calls.find((one) => one.key === `POST ${CONFIG_BASE}/rollback${QUERY}`);
    expect(sent?.body).toEqual({ version: 1, note: "" });
    expect(document.body.textContent).toContain("Version 1 is in force again");
    await closeSnackbar(wrapper);
  });

  it.each([
    ["answer", { json: [{ field: "steps_per_test", before: 8, after: 6 }] }],
    ["failure", { status: 500, json: { code: "x", title: "Old failure" } }],
  ])("ignores a comparison's late %s once another was asked for", async (_what, late) => {
    const slow = held();
    const { wrapper } = await studio({
      [`GET ${CONFIG_BASE}/compare?methodology=wstg&older=1&newer=2`]: () => slow.reply,
      [`GET ${CONFIG_BASE}/compare?methodology=wstg&older=2&newer=2`]: { json: [] },
    });
    await openTab(wrapper, "Versions");
    await fieldNamed(wrapper, "VSelect", "From").setValue(1);
    await fieldNamed(wrapper, "VSelect", "To").setValue(2);
    await flushPromises();
    await fieldNamed(wrapper, "VSelect", "From").setValue(2);
    await flushPromises();
    slow.release(late);
    await flushPromises();
    expect(read(wrapper)).toContain("These two are the same.");
    expect(read(wrapper)).not.toContain("Old failure");
  });
});

describe("Agent Studio: a choice changed before the answer came", () => {
  const OTHER = "WSTG-CONF-06";
  const NEXT = `/api/agents/studio/agent?kind=test&ref=${OTHER}&methodology=wstg`;
  const next = { json: agent({ id: OTHER, name: "HTTP methods", layers: [] }) };
  const pick = async (wrapper: Parameters<typeof fieldNamed>[0], value: string) => {
    await fieldNamed(wrapper, "VAutocomplete", "Agent").setValue(value);
    await flushPromises();
  };

  it.each([
    ["agent", { json: agent({ name: "Old news" }) }],
    ["failure", { status: 500, json: { code: "x", title: "Old failure" } }],
  ])("ignores a late %s", async (_what, late) => {
    const slow = held();
    const { wrapper } = await studio({ [`GET ${NEXT}`]: () => slow.reply });
    await pick(wrapper, `test|${OTHER}`);
    await pick(wrapper, `test|${TEST_ID}`);
    slow.release(late);
    await flushPromises();
    expect(read(wrapper)).toContain("Network configuration");
    expect(read(wrapper)).not.toContain("Old");
  });

  it.each([
    ["values", { json: config({ label: "Old news" }) }],
    ["failure", { status: 500, json: { code: "x", title: "Old failure" } }],
  ])("ignores a level's late %s", async (_what, late) => {
    const slow = held();
    const { wrapper } = await studio({
      [`GET ${CONFIG}`]: () => slow.reply,
      [`GET ${NEXT}`]: next,
      [`GET /api/agents/studio/config/test/${OTHER}${QUERY}`]: {
        json: config({ key: OTHER, label: "The newer test" }),
      },
    });
    await pick(wrapper, `test|${OTHER}`);
    await openTab(wrapper, "Settings");
    slow.release(late);
    await flushPromises();
    expect(read(wrapper)).toContain("The newer test");
    expect(read(wrapper)).not.toContain("Old");
  });
});

describe("Agent Studio: dry run", () => {
  it("shows the first request without calling a model", async () => {
    const { wrapper, calls } = await studio({
      "POST /api/agents/studio/dry-run": { json: dryRun() },
    });
    await openTab(wrapper, "Dry run");
    const run = () => buttonNamed(wrapper, "Show the first request");
    expect(run().attributes("disabled")).toBeDefined();
    await fieldNamed(wrapper, "VSelect", "Pentest").setValue("p-1");
    await run().trigger("click");
    await flushPromises();
    const text = read(wrapper);
    expect(text).toContain("This is the first request of a fresh mission.");
    expect(text).toContain("Engagement: Shop.");
    expect(text).toContain("System prompt (version 0)");
    expect(text).toContain(
      "OpenAI gpt-6-luna (The test-agent role) · temperature 0.3 · 6 steps · 1 tools",
    );
    expect(calls.find((one) => one.key === "POST /api/agents/studio/dry-run")?.body).toEqual({
      pentest_id: "p-1",
      test_id: TEST_ID,
    });
  });

  it("says when no model is chosen, and when the request cannot be built", async () => {
    let fail = false;
    const { wrapper } = await studio({
      "POST /api/agents/studio/dry-run": () =>
        fail
          ? { status: 404, json: { code: "no_such_agent", title: "This pentest has no such test" } }
          : {
              json: dryRun({
                model: { provider: null, model: null, source: "none" },
                temperature: null,
              }),
            },
    });
    await openTab(wrapper, "Dry run");
    await fieldNamed(wrapper, "VSelect", "Pentest").setValue("p-1");
    await press(wrapper, "Show the first request");
    await flushPromises();
    expect(read(wrapper)).toContain("none chosen (Nothing chosen) · temperature Not set");
    fail = true;
    await press(wrapper, "Show the first request");
    await flushPromises();
    expect(read(wrapper)).toContain("This pentest has no such test");
    expect(read(wrapper)).not.toContain("System prompt (version");
  });

  it("starts from the pentest picked above, and forgets the answer when the agent changes", async () => {
    const { wrapper } = await studio(
      {
        "POST /api/agents/studio/dry-run": { json: dryRun() },
        [`GET ${AGENT}&pentest=p-1`]: { json: agent() },
      },
      `${START}&pentest=p-1`,
    );
    await openTab(wrapper, "Dry run");
    expect(fieldNamed(wrapper, "VSelect", "Pentest").props("modelValue")).toBe("p-1");
    await press(wrapper, "Show the first request");
    await flushPromises();
    expect(read(wrapper)).toContain("Engagement: Shop.");
    await fieldNamed(wrapper, "VSelect", "Pentest (optional)").setValue(null);
    await flushPromises();
  });
});

describe("Agent Studio: what an agent lacks", () => {
  it("says which tools are switched off, and when no model or provider is named", async () => {
    const found = agent({
      tools: [tool({ allowed: false })],
      model: { provider: null, model: "local-model", source: "role" },
    });
    const { wrapper } = await studio({ [`GET ${AGENT}`]: { json: found } });
    expect(read(wrapper)).toContain("switched off here");
    expect(read(wrapper)).toContain("local-model (The test-agent role)");
  });

  it("shows no model line for an agent that has none", async () => {
    const { wrapper } = await studio({ [`GET ${AGENT}`]: { json: agent({ model: null }) } });
    expect(read(wrapper)).not.toContain("Model:");
  });

  it("names the model alone when its provider is not known", async () => {
    const { wrapper } = await studio({
      "POST /api/agents/studio/dry-run": {
        json: dryRun({ model: { provider: null, model: "local-model", source: "role" } }),
      },
    });
    await openTab(wrapper, "Dry run");
    await fieldNamed(wrapper, "VSelect", "Pentest").setValue("p-1");
    await press(wrapper, "Show the first request");
    await flushPromises();
    expect(read(wrapper)).toContain("local-model (The test-agent role)");
  });

  it("says only a test agent has a request, when the agent changes under the dry run", async () => {
    const { wrapper } = await studio({
      "GET /api/agents/studio/agent?kind=category&ref=WSTG-CONF&methodology=wstg": {
        json: agent({ kind: "category", id: "WSTG-CONF", model_driven: false, layers: [] }),
      },
      [`GET /api/agents/studio/config/test/WSTG-CONF${QUERY}`]: { json: config() },
      [`GET /api/agents/studio/config/category/WSTG-CONF${QUERY}`]: { json: config() },
    });
    await openTab(wrapper, "Dry run");
    await fieldNamed(wrapper, "VAutocomplete", "Agent").setValue("category|WSTG-CONF");
    await flushPromises();
    expect(read(wrapper)).toContain("only a test agent has a request to show");
  });
});

describe("Agent Studio: pickers changed with a test agent shown", () => {
  it("lists the new methodology's agents", async () => {
    const house = overview({
      methodology_id: "house",
      commander: { ...tree, name: "House commander" },
    });
    const { wrapper } = await studio({
      "GET /api/agents/overview?methodology=house": { json: house },
      "GET /api/agents/studio/agent?kind=commander&ref=commander&methodology=house": {
        json: commander(),
      },
    });
    await fieldNamed(wrapper, "VSelect", "Methodology").setValue("house");
    await flushPromises();
    const items = fieldNamed(wrapper, "VAutocomplete", "Agent").props("items") as {
      title: string;
    }[];
    expect(items[0]?.title).toBe("House commander");
  });

  it("goes back to the test's own level when the pentest is cleared", async () => {
    const { wrapper } = await studio(
      {
        [`GET ${AGENT}&pentest=p-1`]: { json: agent() },
        [`GET /api/agents/studio/config/pentest/p-1${QUERY}`]: {
          json: config({ level: "pentest", key: "p-1", label: "This pentest only" }),
        },
      },
      `${START}&pentest=p-1`,
    );
    await openTab(wrapper, "Settings");
    await fieldNamed(wrapper, "VSelect", "Level").setValue("pentest");
    await flushPromises();
    await fieldNamed(wrapper, "VSelect", "Pentest (optional)").setValue(null);
    await flushPromises();
    expect(fieldNamed(wrapper, "VSelect", "Level").props("modelValue")).toBe("test");
    expect(wrapper.find(".v-skeleton-loader").exists()).toBe(false);
  });
});
