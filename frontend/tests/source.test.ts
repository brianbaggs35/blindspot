import { flushPromises } from "@vue/test-utils";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { SourceInfo } from "../src/api/types";
import SourceCard from "../src/views/pentests/SourceCard.vue";
import { emitFrom } from "./pentest-fixtures";
import { dialogButton, held, mockApi, mountWithApp, viewer } from "./helpers";

afterEach(() => {
  vi.restoreAllMocks();
});

const SOURCE = "/api/pentests/p-1/source";
const CONSENT = "/api/pentests/p-1/source/ai-consent";

function info(changes: Partial<SourceInfo> = {}): SourceInfo {
  return {
    filename: "shop.tar.gz",
    sha256: "c".repeat(64),
    archive_bytes: 2048,
    file_count: 120,
    unpacked_bytes: 5 * 1024 * 1024,
    skipped: 3,
    languages: ["Python", "Vue"],
    imported_at: "2026-11-29T10:00:00Z",
    imported_by: "u-1",
    ai_consent: null,
    ...changes,
  };
}

type Handlers = Parameters<typeof mockApi>[0];

async function card(
  found: SourceInfo | null = info(),
  handlers: Handlers = {},
  user?: typeof viewer,
  editable = true,
) {
  const api = mockApi({ [`GET ${SOURCE}`]: { json: found }, ...handlers });
  const mounted = await mountWithApp(
    SourceCard,
    "/",
    { pentestId: "p-1", editable },
    user === undefined ? {} : { user },
  );
  await flushPromises();
  return { ...api, ...mounted };
}

function press(wrapper: Awaited<ReturnType<typeof card>>["wrapper"], label: string) {
  const found = wrapper.findAll("button").find((one) => one.text() === label);
  if (found === undefined) throw new Error(`no ${label} button`);
  return found.trigger("click");
}

async function choose(wrapper: Awaited<ReturnType<typeof card>>["wrapper"], file: File) {
  emitFrom(wrapper.getComponent({ name: "VFileInput" }), "update:modelValue", file);
  await flushPromises();
}

describe("the source code card", () => {
  it("shows what was imported and that sharing with the AI is off", async () => {
    const { wrapper } = await card();
    const text = wrapper.text();
    expect(text).toContain("shop.tar.gz · 120 files · 5.0 MB unpacked");
    expect(text).toContain("Mostly Python, Vue.");
    expect(text).toContain("3 entries were left out");
    expect(text).toContain(`SHA-256 ${"c".repeat(64)}`);
    expect(text).toContain("Off. The AI only hears where a tool found something");
    expect(text).toContain("Replace the code");
    expect(wrapper.getComponent({ name: "VSwitch" }).props("modelValue")).toBe(false);
  });

  it("says one file and one skipped entry in the singular, and leaves out an empty language list", async () => {
    const { wrapper } = await card(info({ file_count: 1, skipped: 1, languages: [] }));
    const text = wrapper.text();
    expect(text).toContain("1 file ·");
    expect(text).toContain("1 entry was left out");
    expect(text).not.toContain("Mostly");
    const none = await card(info({ skipped: 0 }));
    expect(none.wrapper.text()).not.toContain("left out");
  });

  it("offers the import when there is no code, and imports under the file's own name", async () => {
    const { wrapper, fetchMock } = await card(null, {
      [`PUT ${SOURCE}?filename=my%20code.zip`]: { json: info({ filename: "my code.zip" }) },
    });
    expect(wrapper.text()).toContain("Import the code");
    const file = new File(["PK"], "my code.zip");
    await choose(wrapper, file);
    await press(wrapper, "Import");
    await flushPromises();
    const put = fetchMock.mock.calls.find(([, init]) => init?.method === "PUT");
    expect(put?.[0]).toBe(`${SOURCE}?filename=my%20code.zip`);
    expect(put?.[1]?.body).toBe(file);
    expect(wrapper.text()).toContain("The code was imported. Sharing it with the AI is off.");
    expect(wrapper.text()).toContain("my code.zip · 120 files");
  });

  it("does nothing without a file", async () => {
    const { wrapper, fetchMock } = await card(null);
    await wrapper.get("form").trigger("submit");
    await flushPromises();
    expect(fetchMock.mock.calls.some(([, init]) => init?.method === "PUT")).toBe(false);
    const button = wrapper.findAll("button").find((one) => one.text() === "Import");
    expect(button?.attributes("disabled")).toBeDefined();
  });

  it("says why an archive was refused", async () => {
    const { wrapper } = await card(null, {
      [`PUT ${SOURCE}?filename=x.zip`]: {
        status: 422,
        json: { code: "bad_archive", title: "The file is not a valid zip archive" },
      },
    });
    await choose(wrapper, new File(["no"], "x.zip"));
    await press(wrapper, "Import");
    await flushPromises();
    expect(wrapper.text()).toContain("The file is not a valid zip archive");
    expect(wrapper.text()).not.toContain("The code was imported");
  });

  it("asks before letting the code go to the AI, then says who allowed it", async () => {
    const allowed = info({ ai_consent: { by: "ada", at: "2026-11-29T11:00:00Z" } });
    let answered = false;
    const { wrapper, calls } = await card(info(), {
      [`PUT ${CONSENT}`]: () => {
        answered = true;
        return { json: allowed };
      },
    });
    const switchOf = () => wrapper.getComponent({ name: "VSwitch" });
    emitFrom(switchOf(), "update:modelValue", true);
    await flushPromises();
    expect(document.body.textContent).toContain("Only turn this on if the client has agreed");
    expect(answered).toBe(false);
    expect(switchOf().props("modelValue")).toBe(false);
    dialogButton("Allow")?.click();
    await flushPromises();
    expect(calls.find((call) => call.key === `PUT ${CONSENT}`)?.body).toEqual({ allow: true });
  });

  it("shows who allowed it, and stops at once when it is switched off", async () => {
    const allowed = info({ ai_consent: { by: "ada", at: "2026-11-29T11:00:00Z" } });
    const { wrapper, calls } = await card(allowed, { [`PUT ${CONSENT}`]: { json: info() } });
    expect(wrapper.text()).toContain("Allowed by ada on");
    expect(wrapper.getComponent({ name: "VSwitch" }).props("modelValue")).toBe(true);
    emitFrom(wrapper.getComponent({ name: "VSwitch" }), "update:modelValue", false);
    await flushPromises();
    expect(calls.find((call) => call.key === `PUT ${CONSENT}`)?.body).toEqual({ allow: false });
    expect(wrapper.text()).toContain("Sharing with the AI is off.");
    expect(wrapper.text()).toContain("Off. The AI only hears");
  });

  it("says when the switch could not be changed", async () => {
    const allowed = info({ ai_consent: { by: "ada", at: "2026-11-29T11:00:00Z" } });
    const { wrapper } = await card(allowed, {
      [`PUT ${CONSENT}`]: { status: 409, json: { code: "pentest_archived", title: "Archived" } },
    });
    emitFrom(wrapper.getComponent({ name: "VSwitch" }), "update:modelValue", false);
    await flushPromises();
    expect(wrapper.text()).toContain("Archived");
  });

  it("removes the code after asking", async () => {
    const { wrapper, calls } = await card(info(), { [`DELETE ${SOURCE}`]: { status: 204 } });
    await press(wrapper, "Remove the code");
    expect(document.body.textContent).toContain("The imported code is deleted from this machine.");
    dialogButton("Remove")?.click();
    await flushPromises();
    expect(calls.some((call) => call.key === `DELETE ${SOURCE}`)).toBe(true);
    expect(wrapper.text()).toContain("The code was removed.");
    expect(wrapper.text()).toContain("Import the code");
  });

  it("gives a viewer nothing to change", async () => {
    const { wrapper } = await card(info(), {}, viewer, false);
    expect(wrapper.find("form").exists()).toBe(false);
    expect(wrapper.text()).not.toContain("Remove the code");
    expect(wrapper.getComponent({ name: "VSwitch" }).props("disabled")).toBe(true);
    const empty = await card(null, {}, viewer, false);
    expect(empty.wrapper.text()).toContain("No code has been imported.");
  });

  it.each([
    ["answer", { json: info({ filename: "old.tar.gz" }) }],
    ["failure", { status: 500, json: { code: "x", title: "Old failure" } }],
  ])("ignores the late %s for a pentest it has left", async (_what, late) => {
    const slow = held();
    const { wrapper } = await card(info(), {
      [`GET ${SOURCE}`]: () => slow.reply,
      "GET /api/pentests/p-2/source": { json: info({ filename: "newer.tar.gz" }) },
    });
    await wrapper.setProps({ pentestId: "p-2" });
    await flushPromises();
    slow.release(late);
    await flushPromises();
    expect(wrapper.text()).toContain("newer.tar.gz");
    expect(wrapper.text()).not.toContain("Old failure");
    expect(wrapper.text()).not.toContain("old.tar.gz");
  });

  it("says when it could not load, and reloads for another pentest", async () => {
    const { wrapper, fetchMock } = await card(null, {
      [`GET ${SOURCE}`]: { status: 500, json: { code: "boom", title: "Broken" } },
    });
    expect(wrapper.text()).toContain("Broken");
    expect(wrapper.text()).not.toContain("No code has been imported.");
    await wrapper.setProps({ pentestId: "p-2" });
    await flushPromises();
    expect(fetchMock.mock.calls.some(([path]) => path === "/api/pentests/p-2/source")).toBe(true);
  });
});
