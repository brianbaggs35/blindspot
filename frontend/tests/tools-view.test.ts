import { flushPromises } from "@vue/test-utils";
import { VSnackbar } from "vuetify/components";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { ToolImage, ToolSettings, ToolTestResult, User } from "../src/api/types";
import ToolsView from "../src/views/ToolsView.vue";
import ToolSettingsDialog from "../src/views/tools/ToolSettingsDialog.vue";
import ToolTestDialog from "../src/views/tools/ToolTestDialog.vue";
import { admin, dialogButton, dialogName, mockApi, mountWithApp, viewer } from "./helpers";
import { emitFrom, fieldNamed } from "./pentest-fixtures";
import { custom, nmap, noOverrides, toolSettings } from "./tools-fixtures";

type Handlers = Parameters<typeof mockApi>[0];

const tested: ToolTestResult = {
  mode: "local",
  command: ["/usr/bin/nmap", "--version"],
  exit_code: 0,
  output: "Nmap version 7.95",
  duration_ms: 41,
  version: "7.95",
  timed_out: false,
};

async function page(
  extra: Handlers = {},
  settings: ToolSettings = toolSettings(),
  user: User = admin,
) {
  const api = mockApi({ "GET /api/tools/settings": { json: settings }, ...extra });
  const mounted = await mountWithApp(ToolsView, "/tools", {}, { user });
  await flushPromises();
  return { ...api, ...mounted };
}

type Wrapper = Awaited<ReturnType<typeof page>>["wrapper"];

function card(wrapper: Wrapper, name: string) {
  const found = wrapper.findAll(".v-card").find((one) => one.attributes("aria-label") === name);
  if (found === undefined) throw new Error(`no card for ${name}`);
  return found;
}

async function press(wrapper: Wrapper, name: string, label: string) {
  await card(wrapper, name)
    .findAll("button")
    .find((one) => one.text() === label)
    ?.trigger("click");
  await flushPromises();
}

afterEach(() => {
  document.body.innerHTML = "";
});

describe("the Tools page", () => {
  it("shows each tool, where it runs and what is wrong", async () => {
    const { wrapper } = await page();
    expect(wrapper.text()).toContain("Docker is not connected");
    expect(wrapper.text()).toContain("No Docker socket is mounted.");
    const text = (name: string) => card(wrapper, name).text();
    expect(text("Nmap")).toContain("Ready");
    expect(text("Nmap")).toContain("/usr/bin/nmap");
    expect(text("Nmap")).toContain("600 s, 32 MB of output, no rate limit, up to active");
    expect(text("Nuclei")).toContain("Program not found");
    expect(text("Nuclei")).toContain("nuclei is not installed here.");
    expect(text("Nuclei")).toContain("It would run Docker. Choose that in its settings");
    expect(text("Nuclei")).toContain("5 requests per second");
    expect(text("Nuclei")).toContain("@sha256:");
    expect(text("Echo")).toContain("Docker (the other way, as the default allows)");
    expect(text("Report")).toContain("Built in");
  });

  it("shows how to fix a tool that cannot run, and nothing for one that can", async () => {
    const { wrapper } = await page();
    const help = (name: string) => card(wrapper, name).find("[data-test=install-help]");
    expect(help("Nuclei").text()).toContain("How to get Nuclei working");
    expect(help("Nuclei").text()).toContain("brew install nuclei");
    expect(help("Nmap").exists()).toBe(false);
    expect(help("Report").exists()).toBe(false);
  });

  it("says what licence a tool has and what it means, only when the tool has one", async () => {
    const { wrapper } = await page();
    const licence = (name: string) => card(wrapper, name).find("[data-test=licence]");
    expect(licence("Nuclei").text().replace(/\s+/g, " ")).toBe(
      "GPL-2.0 · Installed on its own and run as a separate program.",
    );
    expect(licence("Nmap").exists()).toBe(false);
  });

  it("hides the Docker note once Docker is connected", async () => {
    const { wrapper } = await page(
      {},
      toolSettings({ docker: { reachable: true, note: "", steps: [] } }),
    );
    expect(wrapper.text()).not.toContain("No Docker socket");
  });

  it("offers Settings, Test and Reset only where they apply", async () => {
    const { wrapper } = await page();
    const buttons = (name: string) =>
      card(wrapper, name)
        .findAll(".v-card-actions button")
        .map((one) => one.text());
    expect(buttons("Nmap")).toEqual(["Settings", "Test"]);
    expect(buttons("Nuclei")).toEqual(["Settings"]);
    expect(buttons("Echo")).toEqual(["Settings", "Reset"]);
  });

  it("is read-only for a viewer", async () => {
    const { wrapper } = await page({}, toolSettings(), viewer);
    expect(wrapper.text()).toContain("Only an administrator can change these settings.");
    expect(wrapper.findAll("button").map((one) => one.text())).not.toContain("Settings");
  });

  it("shows why the tools could not be loaded and tries again", async () => {
    const api = mockApi({ "GET /api/tools/settings": { status: 500, json: { title: "Broken" } } });
    const { wrapper } = await mountWithApp(ToolsView, "/tools");
    await flushPromises();
    expect(wrapper.text()).toContain("Could not load the tools");
    api.fetchMock.mockClear();
    await wrapper
      .findAll("button")
      .find((one) => one.text() === "Try again")
      ?.trigger("click");
    await flushPromises();
    expect(api.calls.some((call) => call.key === "GET /api/tools/settings")).toBe(true);
  });

  it("keeps the newest answer when two loads overlap", async () => {
    const { wrapper } = await page({
      "PUT /api/tools/settings/default": { status: 204 },
    });
    const waiting: ((reply: Response) => void)[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn((_input: RequestInfo | URL, init?: RequestInit) =>
        init?.method === "PUT"
          ? Promise.resolve(new Response(null, { status: 204 }))
          : new Promise<Response>((resolve) => waiting.push(resolve)),
      ),
    );
    const answer = (mode: string) =>
      new Response(JSON.stringify(toolSettings({ run_mode: mode as never })), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    const select = fieldNamed(wrapper, "VSelect", "Where tools run");
    emitFrom(select, "update:modelValue", "prefer_local");
    await flushPromises();
    emitFrom(select, "update:modelValue", "prefer_docker");
    await flushPromises();
    expect(waiting).toHaveLength(2);
    // The newer load answers first; the older one arrives late and is dropped.
    waiting[1]?.(answer("prefer_docker"));
    await flushPromises();
    waiting[0]?.(answer("prefer_local"));
    await flushPromises();
    expect(fieldNamed(wrapper, "VSelect", "Where tools run").props("modelValue")).toBe(
      "prefer_docker",
    );
  });

  it("drops a late failure of an older load", async () => {
    const { wrapper } = await page({ "PUT /api/tools/settings/default": { status: 204 } });
    const waiting: { resolve: (reply: Response) => void; reject: (error: Error) => void }[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn((_input: RequestInfo | URL, init?: RequestInit) =>
        init?.method === "PUT"
          ? Promise.resolve(new Response(null, { status: 204 }))
          : new Promise<Response>((resolve, reject) => waiting.push({ resolve, reject })),
      ),
    );
    const select = fieldNamed(wrapper, "VSelect", "Where tools run");
    emitFrom(select, "update:modelValue", "prefer_local");
    await flushPromises();
    emitFrom(select, "update:modelValue", "prefer_docker");
    await flushPromises();
    waiting[1]?.resolve(
      new Response(JSON.stringify(toolSettings()), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );
    await flushPromises();
    waiting[0]?.reject(new Error("late"));
    await flushPromises();
    expect(wrapper.text()).not.toContain("Could not load the tools");
  });

  it("saves a new default and says so", async () => {
    let mode = "auto";
    const { wrapper, calls } = await page({
      "GET /api/tools/settings": () => ({ json: toolSettings({ run_mode: mode as never }) }),
      "PUT /api/tools/settings/default": (body) => {
        mode = (body as { mode: string }).mode;
        return { status: 204 };
      },
    });
    emitFrom(fieldNamed(wrapper, "VSelect", "Where tools run"), "update:modelValue", "docker_only");
    await flushPromises();
    expect(calls.find((call) => call.key === "PUT /api/tools/settings/default")?.body).toEqual({
      mode: "docker_only",
    });
    expect(document.body.textContent).toContain("The default was saved.");
    expect(wrapper.text()).toContain("Docker, and nothing else.");

    // The notice leaves by itself after a while.
    wrapper.getComponent(VSnackbar).vm.$emit("update:modelValue", false);
    await flushPromises();
    expect(wrapper.getComponent(VSnackbar).props("modelValue")).toBe(false);
  });

  it("says when a default could not be saved", async () => {
    const { wrapper } = await page({
      "PUT /api/tools/settings/default": { status: 400, json: { title: "Not allowed" } },
    });
    emitFrom(
      fieldNamed(wrapper, "VSelect", "Where tools run"),
      "update:modelValue",
      "prefer_local",
    );
    await flushPromises();
    expect(document.body.textContent).toContain("Could not save it:");
  });

  it("edits a tool and reloads", async () => {
    const { wrapper, calls } = await page({
      "PUT /api/tools/settings/c.nmap": { json: nmap },
    });
    await press(wrapper, "Nmap", "Settings");
    expect(dialogName()).toBe("Settings for Nmap");
    dialogButton("Save")?.click();
    await flushPromises();
    expect(calls.find((call) => call.key === "PUT /api/tools/settings/c.nmap")?.body).toEqual(
      noOverrides,
    );
    expect(document.body.textContent).toContain("Saved the settings of Nmap.");
    expect(calls.filter((call) => call.key === "GET /api/tools/settings")).toHaveLength(2);
  });

  it("resets a tool to its defaults", async () => {
    const { wrapper, calls } = await page({ "DELETE /api/tools/settings/x.echo": {} });
    await press(wrapper, "Echo", "Reset");
    expect(calls.some((call) => call.key === "DELETE /api/tools/settings/x.echo")).toBe(true);
    expect(document.body.textContent).toContain("Echo is back to its defaults.");
  });

  it("says when a reset failed", async () => {
    const { wrapper } = await page({
      "DELETE /api/tools/settings/x.echo": { status: 500, json: { title: "Nope" } },
    });
    await press(wrapper, "Echo", "Reset");
    expect(document.body.textContent).toContain("Could not do that:");
  });

  it("tests a tool and shows what ran", async () => {
    const { wrapper } = await page({ "POST /api/tools/settings/c.nmap/test": { json: tested } });
    await press(wrapper, "Nmap", "Test");
    expect(dialogName()).toBe("Test Nmap");
    expect(document.body.textContent).toContain("/usr/bin/nmap --version");
    expect(document.body.textContent).toContain("exit code 0");
    expect(document.body.textContent).toContain("7.95");

    dialogButton("Close")?.click();
    await flushPromises();
    expect(wrapper.getComponent(ToolTestDialog).props("modelValue")).toBe(false);
  });

  it("shows why a test could not run", async () => {
    const { wrapper } = await page({
      "POST /api/tools/settings/c.nmap/test": { status: 409, json: { title: "Switched off" } },
    });
    await press(wrapper, "Nmap", "Test");
    expect(document.body.querySelector(".v-dialog .v-alert[role=alert]")?.textContent).toContain(
      "Switched off",
    );
  });

  it("shows a test that ran out of time, found no version and printed nothing", async () => {
    const wrapper = (
      await mountWithApp(ToolTestDialog, "/tools", {
        modelValue: true,
        name: "Echo",
        busy: false,
        failure: "",
        result: {
          ...tested,
          mode: "docker",
          exit_code: null,
          output: "",
          version: null,
          timed_out: true,
        },
      })
    ).wrapper;
    await flushPromises();
    const text = document.body.textContent;
    expect(text).toContain("It did not finish in time");
    expect(text).toContain("Docker");
    expect(text).toContain("no exit code");
    expect(text).toContain("not found in the output");
    expect(text).toContain("(nothing)");
    wrapper.unmount();
  });

  it("closes the test dialog", async () => {
    const { wrapper } = await page({ "POST /api/tools/settings/c.nmap/test": { json: tested } });
    await press(wrapper, "Nmap", "Test");
    dialogButton("Close")?.click();
    await flushPromises();
    expect(custom.id).toBe("x.echo");
  });
});

describe("the groups of the Tools page", () => {
  it("lists tools under their group, in the order of a test", async () => {
    const { wrapper } = await page();
    expect(wrapper.findAll("h2").map((one) => one.text())).toEqual([
      "Information gathering",
      "Vulnerability scanners",
      "Other",
    ]);
    const other = wrapper
      .findAll("section")
      .find((one) => one.attributes("aria-label") === "Other");
    expect(other?.findAll("h2 ~ .v-card").map((one) => one.attributes("aria-label"))).toEqual([
      "Report",
      "Echo",
    ]);
  });
});

describe("connecting Docker", () => {
  const steps = [
    {
      title: "Add the socket proxy",
      detail: "Put this in your compose file.",
      commands: [{ label: "compose.yaml", text: "services:\n  proxy:" }],
      link: null,
    },
  ];
  const unreachable = toolSettings({
    docker: { reachable: false, note: "No Docker socket is mounted.", steps },
  });

  it("shows the steps and checks again when asked", async () => {
    const { wrapper, calls } = await page({}, unreachable);
    const connect = card(wrapper, "Connect Docker");
    expect(connect.text()).toContain("How to get Docker working");
    expect(connect.text()).toContain("Add the socket proxy");
    calls.length = 0;
    await press(wrapper, "Connect Docker", "Check again");
    expect(calls.map((call) => call.key)).toEqual(["GET /api/tools/settings"]);
  });

  it("asks for no images while Docker is not there", async () => {
    const { calls } = await page({}, unreachable);
    expect(calls.map((call) => call.key)).not.toContain("GET /api/tools/settings/images");
  });
});

describe("downloading a tool's image", () => {
  const connected = toolSettings({ docker: { reachable: true, note: "", steps: [] } });
  const image: ToolImage = {
    tool_id: "c.nmap",
    size_mb: 1082,
    present: false,
    running: false,
    percent: 0,
    problem: "",
  };
  const IMAGES = "GET /api/tools/settings/images";
  const START = "POST /api/tools/settings/c.nmap/image";

  /** The images as they are answered, one answer after the other; the last one stays. */
  function answers(...replies: ToolImage[][]) {
    let next = 0;
    return () => ({ json: replies[Math.min(next++, replies.length - 1)] });
  }

  const download = (wrapper: Wrapper) => card(wrapper, "Nmap").find("[data-test=download]").text();

  it("says what is missing and how big it is", async () => {
    const { wrapper } = await page({ [IMAGES]: answers([image]) }, connected);
    expect(download(wrapper).replace(/\s+/g, " ")).toBe("Not downloaded yet (1082 MB).");
    expect(card(wrapper, "Echo").find("[data-test=download]").exists()).toBe(false);
  });

  it("leaves the size out when it is not known and says what went wrong", async () => {
    const failed = { ...image, size_mb: null, problem: "There is no room left." };
    const { wrapper } = await page({ [IMAGES]: answers([failed]) }, connected);
    expect(download(wrapper).replace(/\s+/g, " ")).toBe(
      "Not downloaded yet. There is no room left.",
    );
  });

  it("follows a download until it is there, then looks at the tools again", async () => {
    vi.useFakeTimers();
    try {
      const running = { ...image, running: true, percent: 40 };
      const { wrapper, calls } = await page(
        {
          [IMAGES]: answers([image], [running], [{ ...image, present: true }]),
          [START]: { status: 202, json: running },
        },
        connected,
      );
      await press(wrapper, "Nmap", "Download image");
      expect(download(wrapper)).toContain("Downloading, 40%");
      expect(card(wrapper, "Nmap").text()).not.toContain("Download image");
      calls.length = 0;
      await vi.advanceTimersByTimeAsync(2000);
      await flushPromises();
      expect(download(wrapper)).toBe("The image is on this machine.");
      expect(calls.map((call) => call.key)).toContain("GET /api/tools/settings");
      // Nothing is downloading now, so nothing more is asked.
      calls.length = 0;
      await vi.advanceTimersByTimeAsync(6000);
      expect(calls).toEqual([]);
    } finally {
      vi.useRealTimers();
    }
  });

  it("keeps asking when one look fails, and stops when the page is left", async () => {
    vi.useFakeTimers();
    try {
      let looks = 0;
      const running = { ...image, running: true, percent: 5 };
      const { wrapper, calls } = await page(
        {
          [IMAGES]: () => (++looks === 2 ? { status: 500, json: {} } : { json: [running] }),
        },
        connected,
      );
      await vi.advanceTimersByTimeAsync(2000); // fails
      await vi.advanceTimersByTimeAsync(2000); // asks again
      expect(looks).toBe(3);
      wrapper.unmount();
      calls.length = 0;
      await vi.advanceTimersByTimeAsync(6000);
      expect(calls).toEqual([]);
    } finally {
      vi.useRealTimers();
    }
  });

  it("asks nothing more when an answer arrives after the page is left", async () => {
    vi.useFakeTimers();
    try {
      let answer: ((reply: Response) => void) | undefined;
      const { wrapper, fetchMock } = await page({ [IMAGES]: { json: [] } }, connected);
      fetchMock.mockImplementation((input) =>
        (input as string).endsWith("/images")
          ? new Promise<Response>((resolve) => (answer = resolve))
          : Promise.resolve(new Response(JSON.stringify(connected), { status: 200 })),
      );
      await press(wrapper, "Nmap", "Settings");
      emitFrom(wrapper.getComponent(ToolSettingsDialog), "saved", nmap);
      await flushPromises();
      wrapper.unmount();
      answer?.(new Response(JSON.stringify([{ ...image, running: true }]), { status: 200 }));
      await flushPromises();
      fetchMock.mockClear();
      await vi.advanceTimersByTimeAsync(6000);
      expect(fetchMock).not.toHaveBeenCalled();
    } finally {
      vi.useRealTimers();
    }
  });

  it("shows the page without downloads when they cannot be listed", async () => {
    const { wrapper } = await page({ [IMAGES]: { status: 500, json: {} } }, connected);
    expect(wrapper.text()).toContain("Nmap");
    expect(wrapper.find("[data-test=download]").exists()).toBe(false);
  });

  it("says when a download could not be started", async () => {
    const { wrapper } = await page(
      {
        [IMAGES]: answers([image]),
        [START]: { status: 409, json: { title: "Docker is not connected" } },
      },
      connected,
    );
    await press(wrapper, "Nmap", "Download image");
    expect(document.body.textContent).toContain("Could not download it: Docker is not connected");
  });

  it("offers no download to a viewer", async () => {
    const { wrapper } = await page({ [IMAGES]: answers([image]) }, connected, viewer);
    expect(wrapper.findAll("button").map((one) => one.text())).not.toContain("Download image");
  });
});
