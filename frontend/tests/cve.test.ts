import { flushPromises, mount } from "@vue/test-utils";
import { afterEach, describe, expect, it, vi } from "vitest";
import { defineComponent, h, type Component } from "vue";
import { createBlindspotVuetify } from "../src/plugins/vuetify";
import {
  cvssLook,
  epssWords,
  feedWords,
  kevWords,
  nvdLink,
  parseIds,
  share,
  sourceWords,
  unknownWords,
  useCveStatus,
} from "../src/cve";
import CveView from "../src/views/CveView.vue";
import FindingHost from "./cve-finding-host";
import CveCard from "../src/views/cve/CveCard.vue";
import { dated, log4shell, slight, status, troubled, unknown } from "../e2e/data/cve";
import {
  dialogButton,
  dialogName,
  fillDialog,
  mockApi,
  mountWithApp,
  submitDialog,
  viewer,
} from "./helpers";

// The page's words with its line breaks and runs of spaces made single spaces.
function flat(wrapper: { text: () => string }): string {
  return wrapper.text().replace(/\s+/g, " ");
}

afterEach(() => {
  vi.unstubAllGlobals();
});

/** The one place the status composable is mounted, and what it gave. */
const mounted: { shown?: ReturnType<typeof useCveStatus> } = {};
const StatusHost = defineComponent({
  setup() {
    mounted.shown = useCveStatus();
    return () => h("div");
  },
});

function must<T>(value: T | null | undefined): T {
  if (value === null || value === undefined) throw new Error("missing");
  return value;
}

/** Mounts a component that uses Vuetify, with nothing else of the app around it. */
function plain(component: Component, props: object = {}) {
  return mount(component, {
    props,
    attachTo: document.body,
    global: { plugins: [createBlindspotVuetify()] },
  });
}

/** The finding's CVEs card on its own, so a test can change which finding it shows. */
function finding(props: { id?: string; editable?: boolean } = {}) {
  return mount(FindingHost, {
    props,
    attachTo: document.body,
    global: { plugins: [createBlindspotVuetify()] },
  });
}

describe("the words", () => {
  it("reads the CVE ids in any mix of separators, once each, and names what is not one", () => {
    expect(parseIds("cve-2021-44228, CVE-2021-45046\nCVE-2021-44228;CVE-2020-0001")).toEqual({
      ids: ["CVE-2021-44228", "CVE-2021-45046", "CVE-2020-0001"],
      bad: [],
    });
    expect(parseIds("  \n ")).toEqual({ ids: [], bad: [] });
    expect(parseIds("CVE-2021-1 nope GHSA-1234")).toEqual({
      ids: [],
      bad: ["CVE-2021-1", "nope", "GHSA-1234"],
    });
  });

  it("links to the whole record", () => {
    expect(nvdLink("CVE-2021-44228")).toBe("https://nvd.nist.gov/vuln/detail/CVE-2021-44228");
  });

  it("gives each severity a colour and always a word", () => {
    expect(cvssLook("critical")).toEqual({ color: "error", label: "Critical" });
    expect(cvssLook("high")).toEqual({ color: "error", label: "High" });
    expect(cvssLook("medium")).toEqual({ color: "warning", label: "Medium" });
    expect(cvssLook("low")).toEqual({ color: "info", label: "Low" });
    expect(cvssLook(null)).toEqual({ color: "default", label: "Unrated" });
    expect(cvssLook("none")).toEqual({ color: "default", label: "Unrated" });
  });

  it("writes a chance as a share without needless zeros and never rounds up to a certainty", () => {
    expect(share(0)).toBe("0%");
    expect(share(0.00043)).toBe("0.04%");
    expect(share(0.5)).toBe("50%");
    expect(share(0.123)).toBe("12.3%");
    expect(share(0.99999)).toBe("99.99%");
    expect(share(1)).toBe("100%");
  });

  it("says the exploit chance, the KEV entry, the unknown CVE and the lists", () => {
    expect(epssWords({ score: 0.5, percentile: 0.9, date: null })).toBe(
      "50% chance of being exploited in the next 30 days, more likely than 90% of CVEs",
    );
    expect(kevWords(must(log4shell.kev))).toBe(
      "Known to be exploited: Apache Log4j2. Due 2021-12-24.",
    );
    expect(kevWords({ ...must(log4shell.kev), due: null })).toBe(
      "Known to be exploited: Apache Log4j2.",
    );
    expect(unknownWords(unknown)).toBe("NVD did not answer.");
    expect(unknownWords({ ...unknown, notes: [] })).toBe("Nothing is known about this CVE yet.");
    expect(feedWords(must(troubled.feeds[0]))).toBe("Not downloaded yet");
    expect(feedWords(must(status.feeds[0]))).toContain("1500 entries, downloaded");
    expect(sourceWords(true)).toBe("Paused after repeated failures");
    expect(sourceWords(false)).toBe("Available");
  });
});

describe("a CVE card", () => {
  it("shows the score, the exploitation and the chance, in words as well as colour", () => {
    const wrapper = plain(CveCard, { cve: log4shell });
    expect(wrapper.get("[data-test=cvss]").text()).toBe("CVSS 10.0 · Critical");
    expect(wrapper.get("[data-test=kev]").text()).toBe("Exploited in the wild");
    expect(wrapper.get("[data-test=epss]").text()).toBe("EPSS 99.99%");
    expect(wrapper.find("[data-test=stale]").exists()).toBe(false);
    expect(wrapper.find("[data-test=notes]").exists()).toBe(false);
    const text = flat(wrapper);
    expect(text).toContain("Apache Log4j2 JNDI features");
    expect(text).toContain("CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:C/C:H/I:H/A:H");
    expect(text).toContain("Used in ransomware campaigns.");
    expect(text).toContain("Apply updates per vendor instructions.");
    expect(text).toContain("NVD,");
    const link = wrapper.get("a");
    expect(link.attributes("href")).toBe("https://nvd.nist.gov/vuln/detail/CVE-2021-44228");
    expect(link.attributes("rel")).toBe("noopener noreferrer");
    expect(link.text()).toContain("opens in a new tab");
  });

  it("says when what it shows is old and why", () => {
    const wrapper = plain(CveCard, { cve: dated });
    expect(wrapper.get("[data-test=stale]").text()).toBe("Out of date");
    expect(wrapper.get("[data-test=notes]").text()).toContain("from 3 days ago");
    expect(wrapper.find("[data-test=kev]").exists()).toBe(false);
  });

  it("says why a CVE is unknown instead of showing an empty card", () => {
    const wrapper = plain(CveCard, { cve: unknown });
    expect(wrapper.get("[data-test=unknown]").text()).toBe("NVD did not answer.");
    expect(wrapper.find("dl").exists()).toBe(false);
    expect(wrapper.find("[data-test=notes]").exists()).toBe(false);
  });

  it("copes with a CVE that has no score, no description and came from CIRCL", () => {
    const wrapper = plain(CveCard, { cve: slight });
    expect(wrapper.find("[data-test=cvss]").exists()).toBe(false);
    const text = flat(wrapper);
    expect(text).toContain("No description.");
    expect(text).toContain("CIRCL,");
    expect(text).not.toContain("Published");
    expect(wrapper.get("[data-test=notes]").text()).toContain("EPSS score is from 2 days ago");
  });
});

describe("the status of the CVE data", () => {
  async function probe(handlers: Parameters<typeof mockApi>[0]) {
    mockApi(handlers);
    const wrapper = plain(StatusHost);
    await flushPromises();
    return { wrapper, shown: must(mounted.shown) };
  }

  it("loads, downloads and saves the key", async () => {
    const { shown } = await probe({
      "GET /api/cve/status": { json: status },
      "POST /api/cve/refresh": { json: troubled.feeds },
      "PUT /api/cve/settings": { json: { ...status, nvd_key: true, nvd_key_last4: "5555" } },
    });
    expect(shown.state.value).toBe("ready");
    expect(shown.status.value?.nvd_key).toBe(false);
    await shown.download();
    expect(shown.status.value?.feeds).toEqual(troubled.feeds);
    expect(shown.working.value).toBe(false);
    await shown.saveKey("11111111-2222");
    expect(shown.status.value?.nvd_key_last4).toBe("5555");
  });

  it("keeps what it has when a refresh fails and says why", async () => {
    const { shown } = await probe({
      "GET /api/cve/status": { json: status },
      "POST /api/cve/refresh": { status: 500, json: { title: "Broken", code: "boom" } },
    });
    await shown.download();
    expect(shown.failure.value).toBe("Broken");
    expect(shown.status.value?.feeds).toEqual(status.feeds);
    expect(shown.working.value).toBe(false);
  });

  it("says it could not load, and loads again on retry", async () => {
    const replies: { status?: number; json: unknown }[] = [
      { status: 503, json: { title: "Down", code: "down" } },
      { json: status },
    ];
    const { shown } = await probe({
      "GET /api/cve/status": () => replies.shift() ?? { json: status },
    });
    expect(shown.state.value).toBe("error");
    expect(shown.failure.value).toBe("Down");
    shown.retry();
    expect(shown.state.value).toBe("loading");
    await flushPromises();
    expect(shown.state.value).toBe("ready");
    expect(shown.failure.value).toBe("");
  });

  it("drops an answer that arrives after the page was left", async () => {
    let release: (value: Response) => void = () => undefined;
    vi.stubGlobal(
      "fetch",
      vi.fn(() => new Promise<Response>((done) => (release = done))),
    );
    const wrapper = plain(StatusHost);
    const shown = must(mounted.shown);
    wrapper.unmount();
    release(
      new Response(JSON.stringify(status), { headers: { "Content-Type": "application/json" } }),
    );
    await flushPromises();
    expect(shown.status.value).toBeNull();
  });

  it("drops a failure and a download that arrive after the page was left", async () => {
    const fails: ((reason: Error) => void)[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(() => new Promise<Response>((_done, fail) => fails.push(fail))),
    );
    const wrapper = plain(StatusHost);
    const shown = must(mounted.shown);
    const downloading = shown.download();
    wrapper.unmount();
    for (const fail of fails) fail(new Error("late"));
    await downloading;
    await flushPromises();
    expect(shown.failure.value).toBe("");
    expect(shown.state.value).toBe("loading");
  });

  it("keeps what it shows when a later load fails, and downloads before the first load worked", async () => {
    const replies: { status?: number; json: unknown }[] = [
      { json: status },
      { status: 503, json: { title: "Down", code: "down" } },
    ];
    const { shown } = await probe({
      "GET /api/cve/status": () => replies.shift() ?? { json: status },
    });
    shown.retry();
    await flushPromises();
    expect(shown.state.value).toBe("ready");
    expect(shown.status.value).not.toBeNull();
    expect(shown.failure.value).toBe("Down");
    const lonely = await probe({
      "GET /api/cve/status": { status: 503, json: { title: "Down", code: "down" } },
      "POST /api/cve/refresh": { json: status.feeds },
    });
    await lonely.shown.download();
    expect(lonely.shown.status.value).toBeNull();
  });
});

describe("the CVE data page", () => {
  async function open(
    handlers: Parameters<typeof mockApi>[0] = {},
    user = undefined as typeof viewer | undefined,
  ) {
    const api = mockApi({ "GET /api/cve/status": { json: status }, ...handlers });
    const mounted = await mountWithApp(CveView, "/cve", {}, user ? { user } : {});
    await flushPromises();
    return { ...api, ...mounted };
  }

  it("shows how fresh each list is, each service, and that no key is set", async () => {
    const { wrapper } = await open();
    expect(wrapper.get("h1").text()).toBe("CVE data");
    const text = flat(wrapper);
    expect(text).toContain("CISA Known Exploited Vulnerabilities");
    expect(text).toContain("Up to date");
    expect(wrapper.get("[data-test=service-NVD]").text()).toContain("Available");
    expect(wrapper.get("[data-test=feed-kev]").text()).toContain("Checked");
    expect(wrapper.get("[data-test=key-state]").text()).toBe(
      "No NVD key is set: NVD allows 5 requests in 30 seconds.",
    );
    expect(wrapper.find("[data-test=feed-error]").exists()).toBe(false);
  });

  it("says what is wrong: a list that failed, one that is old, a service that is paused", async () => {
    const { wrapper } = await open({ "GET /api/cve/status": { json: troubled } });
    expect(wrapper.get("[data-test=feed-kev]").text()).toContain("Out of date");
    expect(wrapper.get("[data-test=feed-kev]").text()).toContain("Not downloaded yet");
    expect(wrapper.get("[data-test=feed-error]").text()).toBe(
      "The last download failed: CISA KEV did not answer",
    );
    expect(wrapper.get("[data-test=feed-epss]").text()).not.toContain("Checked");
    expect(wrapper.get("[data-test=service-NVD]").text()).toContain(
      "Paused after repeated failures",
    );
    expect(wrapper.get("[data-test=key-state]").text()).toBe(
      "An NVD key is set (ends in 5555): 50 requests in 30 seconds.",
    );
  });

  it("downloads now and shows the new state of the lists", async () => {
    const { wrapper, calls } = await open({
      "POST /api/cve/refresh": { json: troubled.feeds },
    });
    const button = wrapper.findAll("button").find((one) => one.text() === "Download now");
    await button?.trigger("click");
    await flushPromises();
    expect(calls.map((one) => one.key)).toContain("POST /api/cve/refresh");
    expect(flat(wrapper)).toContain("The last download failed: CISA KEV did not answer");
  });

  it("sets the key, shows only its end, and removes it again", async () => {
    const { wrapper, calls } = await open({
      "PUT /api/cve/settings": (body) => ({
        json: {
          ...status,
          nvd_key: (body as { nvd_api_key: string | null }).nvd_api_key !== null,
          nvd_key_last4: "5555",
        },
      }),
    });
    await wrapper
      .findAll("button")
      .find((one) => one.text() === "NVD key")
      ?.trigger("click");
    await flushPromises();
    expect(dialogName()).toBe("NVD API key");
    await fillDialog({ "input[type=password]": "11111111-2222-3333-4444-555555555555" });
    await submitDialog();
    expect(calls.at(-1)).toEqual({
      key: "PUT /api/cve/settings",
      body: { nvd_api_key: "11111111-2222-3333-4444-555555555555" },
    });
    expect(wrapper.get("[data-test=key-state]").text()).toContain("ends in 5555");
    await wrapper
      .findAll("button")
      .find((one) => one.text() === "NVD key")
      ?.trigger("click");
    await flushPromises();
    await submitDialog();
    expect(calls.at(-1)).toEqual({ key: "PUT /api/cve/settings", body: { nvd_api_key: null } });
  });

  it("says why the key was refused and keeps the dialog open", async () => {
    const { wrapper } = await open({
      "PUT /api/cve/settings": { status: 422, json: { title: "Not a key", code: "invalid" } },
    });
    await wrapper
      .findAll("button")
      .find((one) => one.text() === "NVD key")
      ?.trigger("click");
    await flushPromises();
    await fillDialog({ "input[type=password]": "x" });
    await submitDialog();
    expect(document.body.querySelector(".v-dialog [role=alert]")?.textContent).toContain(
      "Not a key",
    );
    expect(dialogButton("Save")).toBeDefined();
  });

  it("closes the key dialog without saving", async () => {
    const { wrapper, calls } = await open();
    await wrapper
      .findAll("button")
      .find((one) => one.text() === "NVD key")
      ?.trigger("click");
    await flushPromises();
    dialogButton("Cancel")?.click();
    await flushPromises();
    expect(calls.some((one) => one.key.startsWith("PUT"))).toBe(false);
  });

  it("gives a viewer the page but not the buttons", async () => {
    const { wrapper } = await open({}, viewer);
    expect(wrapper.findAll("button").some((one) => one.text() === "Download now")).toBe(false);
    expect(wrapper.findAll("button").some((one) => one.text() === "NVD key")).toBe(false);
  });

  it("looks up a CVE by id, and refuses what is not one before asking", async () => {
    const { wrapper, calls } = await open({
      "GET /api/cve/CVE-2021-44228": { json: log4shell },
      "GET /api/cve/CVE-2000-0001": { status: 503, json: { title: "Unreachable", code: "x" } },
    });
    const field = wrapper.get("input[aria-label='CVE id'], input");
    const inputs = wrapper.findAll("input");
    const id = inputs.find((one) => one.attributes("aria-label") === "CVE id") ?? field;
    await id.setValue("not an id");
    await flushPromises();
    expect(flat(wrapper)).toContain("This is not a CVE id");
    const look = () => wrapper.findAll("button").find((one) => one.text() === "Look up");
    expect(look()?.attributes("disabled")).toBeDefined();
    await id.setValue(" cve-2021-44228 ");
    await look()?.trigger("click");
    await wrapper.get("form").trigger("submit");
    await flushPromises();
    expect(calls.map((one) => one.key)).toContain("GET /api/cve/CVE-2021-44228");
    expect(wrapper.get("[data-test=cve-CVE-2021-44228]").text()).toContain("CVSS 10.0");
    await id.setValue("CVE-2000-0001");
    await wrapper.get("form").trigger("submit");
    await flushPromises();
    expect(flat(wrapper)).toContain("Unreachable");
    expect(wrapper.find("[data-test=cve-CVE-2021-44228]").exists()).toBe(false);
  });

  it("finds the CVEs of a product and version, naming only what was filled in", async () => {
    const { wrapper, calls } = await open({
      "POST /api/cve/match": { json: { cves: [log4shell, dated] } },
    });
    const forms = wrapper.findAll("form");
    const form = forms[1];
    if (form === undefined) throw new Error("no form");
    const fields = form.findAll("input");
    await fields[0]?.setValue(" log4j ");
    await fields[1]?.setValue("2.14.1");
    await form.trigger("submit");
    await flushPromises();
    expect(calls.at(-1)).toEqual({
      key: "POST /api/cve/match",
      body: { product: "log4j", version: "2.14.1" },
    });
    expect(wrapper.get("[role=status]").text()).toBe("2 CVEs, the most worrying first.");
    await fields[2]?.setValue("apache");
    await fields[3]?.setValue("Maven");
    await form.trigger("submit");
    await flushPromises();
    expect(calls.at(-1)?.body).toEqual({
      product: "log4j",
      version: "2.14.1",
      vendor: "apache",
      ecosystem: "Maven",
    });
  });

  it("says when nothing matches, when one does, and when the services cannot be reached", async () => {
    const replies = [
      { json: { cves: [] } },
      { json: { cves: [log4shell] } },
      { status: 503, json: { title: "The CVE services could not be reached", code: "cve" } },
    ];
    const { wrapper } = await open({
      "POST /api/cve/match": () => replies.shift() ?? { json: { cves: [] } },
    });
    const form = wrapper.findAll("form")[1];
    if (form === undefined) throw new Error("no form");
    const fields = form.findAll("input");
    await fields[0]?.setValue("x");
    await fields[1]?.setValue("1");
    await form.trigger("submit");
    await flushPromises();
    expect(wrapper.get("[data-test=no-matches]").text()).toContain("No CVE was found");
    await form.trigger("submit");
    await flushPromises();
    expect(wrapper.get("[role=status]").text()).toBe("1 CVE, the most worrying first.");
    await form.trigger("submit");
    await flushPromises();
    expect(flat(wrapper)).toContain("The CVE services could not be reached");
    expect(wrapper.find("[data-test=no-matches]").exists()).toBe(false);
  });

  it("says it could not load and offers to try again", async () => {
    const { wrapper } = await open({
      "GET /api/cve/status": { status: 503, json: { title: "Down", code: "down" } },
    });
    expect(flat(wrapper)).toContain("The CVE data could not be loaded");
    expect(flat(wrapper)).toContain("Down");
    const keyButton = wrapper.findAll("button").find((one) => one.text() === "NVD key");
    expect(keyButton?.attributes("disabled")).toBeDefined();
  });

  it("keeps showing the page when a later download fails", async () => {
    const { wrapper } = await open({
      "POST /api/cve/refresh": { status: 500, json: { title: "Broken", code: "boom" } },
    });
    await wrapper
      .findAll("button")
      .find((one) => one.text() === "Download now")
      ?.trigger("click");
    await flushPromises();
    expect(wrapper.get("[role=alert]").text()).toContain("Broken");
    expect(flat(wrapper)).toContain("CISA Known Exploited Vulnerabilities");
  });
});

describe("the CVEs of a finding", () => {
  const PATH = "/api/pentests/p-1/findings/f-1/cves";

  async function open(handlers: Parameters<typeof mockApi>[0], canEdit = true) {
    const api = mockApi(handlers);
    const wrapper = finding({ editable: canEdit });
    await flushPromises();
    return { ...api, wrapper };
  }

  it("shows each CVE with what is known, and says when there are none", async () => {
    const { wrapper } = await open({
      [`GET ${PATH}`]: { json: { cves: [log4shell, dated, unknown] } },
    });
    expect(wrapper.findAll("[data-test^=cve-CVE]")).toHaveLength(3);
    expect(wrapper.get("[data-test=cve-CVE-2021-44228] [data-test=kev]").text()).toBe(
      "Exploited in the wild",
    );
    const empty = await open({ [`GET ${PATH}`]: { json: { cves: [] } } });
    expect(empty.wrapper.get("[data-test=no-cves]").text()).toContain("Add the ones that apply");
    const readOnly = await open({ [`GET ${PATH}`]: { json: { cves: [] } } }, false);
    expect(readOnly.wrapper.get("[data-test=no-cves]").text()).toBe(
      "No CVE is linked to this finding.",
    );
    expect(readOnly.wrapper.findAll("button")).toHaveLength(0);
  });

  it("says it could not load", async () => {
    const { wrapper } = await open({
      [`GET ${PATH}`]: { status: 503, json: { title: "Down", code: "down" } },
    });
    expect(wrapper.get("[role=alert]").text()).toBe("Down");
    expect(wrapper.find("[data-test=no-cves]").exists()).toBe(false);
  });

  it("sets the CVEs from typed ids and names what is not an id before saving", async () => {
    const { wrapper, calls } = await open({
      [`GET ${PATH}`]: { json: { cves: [log4shell] } },
      [`PUT ${PATH}`]: { json: { cves: [log4shell, dated] } },
    });
    await wrapper
      .findAll("button")
      .find((one) => one.text() === "Set the CVEs")
      ?.trigger("click");
    await flushPromises();
    expect(dialogName()).toBe("Set the CVEs of this finding");
    const area = document.body.querySelector<HTMLTextAreaElement>(".v-dialog textarea");
    expect(area?.value).toBe("CVE-2021-44228");
    await fillDialog({ textarea: "CVE-2021-44228 nope" });
    expect(document.body.querySelector(".v-dialog")?.textContent).toContain("Not a CVE id: nope");
    await submitDialog();
    expect(calls.some((one) => one.key === `PUT ${PATH}`)).toBe(false);
    await fillDialog({ textarea: "CVE-2021-44228, cve-2021-45046" });
    await submitDialog();
    expect(calls.at(-1)).toEqual({
      key: `PUT ${PATH}`,
      body: { ids: ["CVE-2021-44228", "CVE-2021-45046"] },
    });
    expect(wrapper.findAll("[data-test^=cve-CVE]")).toHaveLength(2);
    expect(wrapper.emitted("changed")).toBeUndefined();
  });

  it("says why saving failed and keeps the dialog", async () => {
    const { wrapper } = await open({
      [`GET ${PATH}`]: { json: { cves: [] } },
      [`PUT ${PATH}`]: {
        status: 409,
        json: { title: "This finding is in the trash", code: "in_trash" },
      },
    });
    await wrapper
      .findAll("button")
      .find((one) => one.text() === "Set the CVEs")
      ?.trigger("click");
    await flushPromises();
    await fillDialog({ textarea: "CVE-2021-44228" });
    await submitDialog();
    expect(document.body.querySelector(".v-dialog [role=alert]")?.textContent).toContain(
      "in the trash",
    );
  });

  it("finds CVEs by product and version and adds one to the finding", async () => {
    const { wrapper, calls } = await open({
      [`GET ${PATH}`]: { json: { cves: [log4shell] } },
      "POST /api/cve/match": { json: { cves: [log4shell, dated] } },
      [`PUT ${PATH}`]: { json: { cves: [log4shell, dated] } },
    });
    await wrapper
      .findAll("button")
      .find((one) => one.text() === "Find by product and version")
      ?.trigger("click");
    await flushPromises();
    expect(dialogName()).toBe("Find CVEs by product and version");
    await fillDialog({ "input[type=text]": "log4j" });
    const inputs = document.body.querySelectorAll<HTMLInputElement>(".v-dialog input");
    const second = inputs[1];
    if (second) {
      second.value = "2.14.1";
      second.dispatchEvent(new Event("input"));
    }
    await flushPromises();
    await submitDialog();
    const add = Array.from(document.body.querySelectorAll<HTMLButtonElement>(".v-dialog button"));
    expect(add.find((one) => one.textContent.trim() === "On this finding")?.disabled).toBe(true);
    add.find((one) => one.textContent.trim() === "Add to this finding")?.click();
    await flushPromises();
    expect(calls.at(-1)).toEqual({
      key: `PUT ${PATH}`,
      body: { ids: ["CVE-2021-44228", "CVE-2021-45046"] },
    });
    expect(wrapper.findAll("[data-test^=cve-CVE]")).toHaveLength(2);
    dialogButton("Done")?.click();
    await flushPromises();
  });

  it("says why adding failed", async () => {
    const { wrapper } = await open({
      [`GET ${PATH}`]: { json: { cves: [] } },
      "POST /api/cve/match": { json: { cves: [dated] } },
      [`PUT ${PATH}`]: { status: 409, json: { title: "Archived", code: "archived" } },
    });
    await wrapper
      .findAll("button")
      .find((one) => one.text() === "Find by product and version")
      ?.trigger("click");
    await flushPromises();
    await fillDialog({ "input:nth-of-type(1)": "log4j" });
    const [product, version] = Array.from(
      document.body.querySelectorAll<HTMLInputElement>(".v-dialog input"),
    );
    for (const [input, value] of [
      [product, "log4j"],
      [version, "2.14.1"],
    ] as const) {
      must(input).value = value;
      must(input).dispatchEvent(new Event("input"));
    }
    await flushPromises();
    await submitDialog();
    dialogButton("Add to this finding")?.click();
    await flushPromises();
    expect(wrapper.get("[role=alert]").text()).toBe("Archived");
  });

  it("asks again for another finding and ignores an answer that arrives late", async () => {
    const slow: ((value: Response) => void)[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(() => new Promise<Response>((done) => slow.push(done))),
    );
    const json = (cves: unknown[]) =>
      new Response(JSON.stringify({ cves }), { headers: { "Content-Type": "application/json" } });
    const wrapper = finding({ editable: false });
    await wrapper.setProps({ id: "f-2" });
    const [first, second] = slow;
    must(second)(json([dated]));
    await flushPromises();
    must(first)(json([log4shell]));
    await flushPromises();
    expect(wrapper.findAll("[data-test^=cve-CVE]")).toHaveLength(1);
    expect(wrapper.find("[data-test=cve-CVE-2021-45046]").exists()).toBe(true);
  });

  it("drops a failure that arrives after another finding was opened", async () => {
    const slow: ((value: Response) => void)[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(() => new Promise<Response>((done) => slow.push(done))),
    );
    const wrapper = finding({ editable: false });
    await wrapper.setProps({ id: "f-3" });
    const [first, second] = slow;
    must(second)(
      new Response(JSON.stringify({ cves: [] }), {
        headers: { "Content-Type": "application/json" },
      }),
    );
    await flushPromises();
    must(first)(new Response(JSON.stringify({ title: "Late", code: "x" }), { status: 500 }));
    await flushPromises();
    expect(wrapper.find("[role=alert]").exists()).toBe(false);
  });

  it("closes the search with the keyboard", async () => {
    const { wrapper } = await open({ [`GET ${PATH}`]: { json: { cves: [] } } });
    await wrapper
      .findAll("button")
      .find((one) => one.text() === "Find by product and version")
      ?.trigger("click");
    await flushPromises();
    expect(dialogName()).toBe("Find CVEs by product and version");
    const content = Array.from(document.body.querySelectorAll(".v-overlay__content")).at(-1);
    content?.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
    await flushPromises();
    expect(document.body.querySelector(".v-overlay--active[aria-label]")).toBeNull();
  });

  it("closes the dialog without saving", async () => {
    const { wrapper, calls } = await open({ [`GET ${PATH}`]: { json: { cves: [] } } });
    await wrapper
      .findAll("button")
      .find((one) => one.text() === "Set the CVEs")
      ?.trigger("click");
    await flushPromises();
    dialogButton("Cancel")?.click();
    await flushPromises();
    expect(calls.some((one) => one.key.startsWith("PUT"))).toBe(false);
  });
});
