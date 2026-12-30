import { flushPromises } from "@vue/test-utils";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { VRadioGroup, VSelect } from "vuetify/components";
import { POLL_MS, type CertificateJob, type SetupOptions } from "../src/setup";
import JobProgress from "../src/views/setup/JobProgress.vue";
import SetupView from "../src/views/SetupView.vue";
import { admin, mockApi, mountWithApp, type Handler } from "./helpers";
import { GOOD, OPTIONS, job } from "./setup-fixtures";

beforeEach(() => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
});
afterEach(() => {
  vi.useRealTimers();
});

type Wrapper = Awaited<ReturnType<typeof mountWithApp>>["wrapper"];

async function open() {
  return mountWithApp(SetupView, "/setup", {}, { user: null, setupRequired: true });
}

async function type(wrapper: Wrapper, selector: string, value: string, index = 0) {
  await wrapper.findAll(selector).at(index)?.setValue(value);
}

async function press(wrapper: Wrapper, label: string) {
  const button = wrapper.findAll("button").find((one) => one.text() === label);
  if (button === undefined) throw new Error(`no "${label}" button`);
  await button.trigger("click");
  await flushPromises();
}

async function enterCode(wrapper: Wrapper, code = "BLND-AAAA-BBBB-CCCC") {
  await type(wrapper, "input[autocomplete=off]", code);
  await wrapper.get("form").trigger("submit");
  await flushPromises();
}

async function fillAccount(wrapper: Wrapper, email = "ada@example.com") {
  await type(wrapper, "input[autocomplete=name]", "Ada");
  await type(wrapper, "input[autocomplete=username]", "ada");
  await type(wrapper, "input[autocomplete=email]", email);
  await type(wrapper, "input[autocomplete=new-password]", GOOD, 0);
  await type(wrapper, "input[autocomplete=new-password]", GOOD, 1);
}

async function toHttps(wrapper: Wrapper) {
  await enterCode(wrapper);
  await fillAccount(wrapper);
  await wrapper.get("form").trigger("submit");
  await flushPromises();
}

async function chooseLetsEncrypt(wrapper: Wrapper) {
  wrapper.getComponent(VRadioGroup).vm.$emit("update:modelValue", "letsencrypt");
  await flushPromises();
}

async function pickProvider(wrapper: Wrapper, id: string) {
  wrapper.getComponent(VSelect).vm.$emit("update:modelValue", id);
  await flushPromises();
}

function wizardApi(extra: Record<string, Handler> = {}) {
  return mockApi({
    "POST /api/setup/check": { json: OPTIONS },
    "POST /api/auth/setup": { json: admin },
    ...extra,
  });
}

describe("the wizard's first steps", () => {
  it("shows the steps and keeps Continue off until a code is typed", async () => {
    wizardApi();
    const { wrapper } = await open();
    expect(wrapper.get("[aria-current=step]").text()).toBe("1. Setup code");
    const next = wrapper.findAll("button").find((one) => one.text() === "Continue");
    expect(next?.attributes("disabled")).toBeDefined();
  });

  it("says when the code is refused and stays on the step", async () => {
    mockApi({
      "POST /api/setup/check": {
        status: 403,
        json: { code: "setup_code_invalid", title: "That setup code is not right" },
      },
    });
    const { wrapper } = await open();
    await enterCode(wrapper, "wrong");
    expect(wrapper.get("[role=alert]").text()).toContain("not right");
    expect(wrapper.get("[aria-current=step]").text()).toBe("1. Setup code");
  });

  it("moves on once the code is right, and only lets a good account through", async () => {
    const { calls } = wizardApi();
    const { wrapper } = await open();
    await enterCode(wrapper);
    expect(calls[0]?.body).toEqual({ setup_code: "BLND-AAAA-BBBB-CCCC" });
    expect(wrapper.get("[aria-current=step]").text()).toBe("2. Your account");

    const next = () => wrapper.findAll("button").find((one) => one.text() === "Continue");
    expect(next()?.attributes("disabled")).toBeDefined();
    await fillAccount(wrapper, "not-an-address");
    expect(wrapper.text()).toContain("Use an address like name@example.com.");
    expect(next()?.attributes("disabled")).toBeDefined();
    await type(wrapper, "input[autocomplete=email]", "ada@example.com");
    await type(wrapper, "input[autocomplete=new-password]", "different", 1);
    expect(wrapper.text()).toContain("The two passwords are different.");
    expect(next()?.attributes("disabled")).toBeDefined();
    await type(wrapper, "input[autocomplete=new-password]", GOOD, 1);
    expect(next()?.attributes("disabled")).toBeUndefined();
  });

  it("names the account by its username when no name was given", async () => {
    wizardApi();
    const { wrapper } = await open();
    await enterCode(wrapper);
    await fillAccount(wrapper);
    await type(wrapper, "input[autocomplete=name]", "");
    await wrapper.get("form").trigger("submit");
    await flushPromises();
    await press(wrapper, "Continue");
    expect(wrapper.get("dl").text()).toMatch(/Name\s*ada\s*Username/);
  });

  it("goes back a step without losing what was typed", async () => {
    wizardApi();
    const { wrapper } = await open();
    await enterCode(wrapper);
    await fillAccount(wrapper);
    await press(wrapper, "Back");
    expect(wrapper.get("[aria-current=step]").text()).toBe("1. Setup code");
    await wrapper.get("form").trigger("submit");
    await flushPromises();
    expect((wrapper.get("input[autocomplete=username]").element as HTMLInputElement).value).toBe(
      "ada",
    );
  });
});

describe("the self-signed path", () => {
  it("creates the administrator with their email and opens the overview", async () => {
    const { calls } = wizardApi();
    const { wrapper, router, auth } = await open();
    await toHttps(wrapper);
    expect(wrapper.get("[aria-current=step]").text()).toBe("3. HTTPS");
    expect(wrapper.text()).not.toContain("Host name for the certificate");
    await press(wrapper, "Continue");
    expect(wrapper.get("dl").text()).toContain("ada@example.com");
    expect(wrapper.get("dl").text()).toContain("self-signed");
    await press(wrapper, "Create the administrator");
    expect(calls.at(-1)?.body).toEqual({
      setup_code: "BLND-AAAA-BBBB-CCCC",
      username: "ada",
      display_name: "Ada",
      email: "ada@example.com",
      password: GOOD,
    });
    expect(auth.user).toEqual(admin);
    await vi.waitFor(() => {
      expect(router.currentRoute.value.path).toBe("/");
    });
  });

  it("shows what the API refused at the end and lets the person go back", async () => {
    mockApi({
      "POST /api/setup/check": { json: OPTIONS },
      "POST /api/auth/setup": {
        status: 403,
        json: { code: "setup_code_invalid", title: "That setup code is not right" },
      },
    });
    const { wrapper, router } = await open();
    await toHttps(wrapper);
    await press(wrapper, "Continue");
    await press(wrapper, "Create the administrator");
    expect(wrapper.get("[role=alert]").text()).toContain("not right");
    expect(router.currentRoute.value.name).toBe("setup");
    await press(wrapper, "Back");
    expect(wrapper.get("[aria-current=step]").text()).toBe("3. HTTPS");
  });
});

describe("going back from the HTTPS step", () => {
  it("returns to the account", async () => {
    wizardApi();
    const { wrapper } = await open();
    await toHttps(wrapper);
    await press(wrapper, "Back");
    expect(wrapper.get("[aria-current=step]").text()).toContain("2.");
  });
});

describe("the Let's Encrypt path", () => {
  it("cannot be chosen when the certificate tool is missing", async () => {
    const without: SetupOptions = { ...OPTIONS, available: false };
    mockApi({ "POST /api/setup/check": { json: without } });
    const { wrapper } = await open();
    await toHttps(wrapper);
    expect(wrapper.text()).toContain("not part of this installation");
    const radio = wrapper.get("input[type=radio][value=letsencrypt]");
    expect(radio.attributes("disabled")).toBeDefined();
  });

  it("shows no key list when the server offers no providers", async () => {
    mockApi({ "POST /api/setup/check": { json: { ...OPTIONS, providers: [] } } });
    const { wrapper } = await open();
    await toHttps(wrapper);
    await chooseLetsEncrypt(wrapper);
    expect(wrapper.find("[aria-label='Keys in the environment']").exists()).toBe(false);
    await type(wrapper, "input[autocomplete=off]", "");
    expect(wrapper.text()).not.toContain("Use a host name");
    const test = wrapper.findAll("button").find((one) => one.text().includes("Test the keys"));
    expect(test?.attributes("disabled")).toBeDefined();
  });

  it("lists the keys the provider needs, found or not, and will not test without them", async () => {
    const { calls } = wizardApi();
    const { wrapper } = await open();
    await toHttps(wrapper);
    await chooseLetsEncrypt(wrapper);
    const keys = wrapper.get("[aria-label='Keys in the environment']").text();
    expect(keys).toContain("IONOS_PREFIX");
    expect(keys).toContain("found");
    const test = () =>
      wrapper.findAll("button").find((one) => one.text().includes("Test the keys"));
    expect(test()?.attributes("disabled")).toBeUndefined();

    await pickProvider(wrapper, "cloudflare");
    expect(wrapper.get("[aria-label='Keys in the environment']").text()).toContain("not set");
    expect(wrapper.get("[aria-label='Keys in the environment']").text()).toContain(
      "not set (optional)",
    );
    expect(wrapper.text()).toContain("Still missing: CF_Token");
    expect(test()?.attributes("disabled")).toBeDefined();
    expect(calls.some((call) => call.key.includes("verify"))).toBe(false);

    await type(wrapper, "input[autocomplete=off]", "Not A Host");
    expect(wrapper.text()).toContain("Use a host name in lower case");
  });

  it("tests the keys with a progress bar and then lets the person go on", async () => {
    const answers = [job("running", { percent: 60 }), job("succeeded")];
    const { calls } = wizardApi({
      "POST /api/setup/tls/verify": { json: job("running") },
      "POST /api/setup/tls/status": () => ({ json: answers.shift() }),
    });
    const { wrapper } = await open();
    await toHttps(wrapper);
    await chooseLetsEncrypt(wrapper);
    const next = () => wrapper.findAll("button").find((one) => one.text() === "Continue");
    const bar = () => wrapper.get("section [role=progressbar]");
    expect(next()?.attributes("disabled")).toBeDefined();
    expect(wrapper.text()).toContain("Test the keys first");

    await press(wrapper, "Test the keys with Let's Encrypt");
    expect(calls.at(-1)?.body).toEqual({
      setup_code: "BLND-AAAA-BBBB-CCCC",
      host: "blindspot.example.com",
      provider: "ionos",
      email: "ada@example.com",
    });
    expect(bar().attributes("aria-valuenow")).toBe("40");
    expect(wrapper.text()).toContain("Adding the DNS record");
    await vi.advanceTimersByTimeAsync(POLL_MS);
    expect(bar().attributes("aria-valuenow")).toBe("60");
    await vi.advanceTimersByTimeAsync(POLL_MS);
    expect(wrapper.text()).toContain("The keys work for blindspot.example.com.");
    expect(next()?.attributes("disabled")).toBeUndefined();

    await type(wrapper, "input[autocomplete=off]", "other.example.com");
    expect(wrapper.text()).not.toContain("The keys work");
    expect(next()?.attributes("disabled")).toBeDefined();
  });

  it("shows why a test failed, with what the tool said, and what the API refused", async () => {
    let first = true;
    wizardApi({
      "POST /api/setup/tls/verify": () =>
        first
          ? { status: 409, json: { code: "busy", title: "A certificate job is already running" } }
          : { json: job("failed", { error: "Error add txt for domain", percent: 20 }) },
    });
    const { wrapper } = await open();
    await toHttps(wrapper);
    await chooseLetsEncrypt(wrapper);
    await press(wrapper, "Test the keys with Let's Encrypt");
    expect(wrapper.get(".v-alert[role=alert]").text()).toContain("already running");
    first = false;
    await press(wrapper, "Test the keys with Let's Encrypt");
    expect(wrapper.text()).toContain("Error add txt for domain");
    expect(wrapper.text()).toContain("What the certificate tool said");
    expect(wrapper.text()).not.toContain("The keys work");
  });

  it("says so when the progress cannot be read", async () => {
    wizardApi({
      "POST /api/setup/tls/verify": { json: job("running") },
      "POST /api/setup/tls/status": {
        status: 404,
        json: { code: "job_unknown", title: "That check is not known" },
      },
    });
    const { wrapper } = await open();
    await toHttps(wrapper);
    await chooseLetsEncrypt(wrapper);
    await press(wrapper, "Test the keys with Let's Encrypt");
    await vi.advanceTimersByTimeAsync(POLL_MS);
    expect(wrapper.text()).toContain("That check is not known");
  });

  async function throughToTheCertificate(extra: Record<string, Handler>) {
    wizardApi({
      "POST /api/setup/tls/verify": { json: job("succeeded") },
      ...extra,
    });
    const view = await open();
    await toHttps(view.wrapper);
    await chooseLetsEncrypt(view.wrapper);
    await press(view.wrapper, "Test the keys with Let's Encrypt");
    await press(view.wrapper, "Continue");
    expect(view.wrapper.get("dl").text()).toContain("Let's Encrypt certificate for blindspot");
    await press(view.wrapper, "Create the administrator");
    return view;
  }

  it("gets the real certificate after the account is made and says where to go next", async () => {
    const answers = [job("succeeded", { kind: "issue" })];
    const { wrapper, router } = await throughToTheCertificate({
      "POST /api/certificates/issue": { json: job("running", { kind: "issue" }) },
      "GET /api/certificates/jobs/job-1": () => ({ json: answers.shift() }),
    });
    expect(wrapper.text()).toContain("Getting your certificate");
    expect(wrapper.text()).toContain("Continue without it");
    await vi.advanceTimersByTimeAsync(POLL_MS);
    const link = wrapper.get("a[href='https://blindspot.example.com']");
    expect(link.text()).toBe("https://blindspot.example.com");
    await press(wrapper, "Continue");
    await vi.waitFor(() => {
      expect(router.currentRoute.value.path).toBe("/");
    });
  });

  it("lets the person try again or carry on when the certificate fails", async () => {
    let attempt = 0;
    const { wrapper, router } = await throughToTheCertificate({
      "POST /api/certificates/issue": () => {
        attempt += 1;
        return attempt === 1
          ? { status: 409, json: { code: "acme_missing", title: "The tool is missing" } }
          : { json: job("failed", { kind: "issue", error: "Let's Encrypt said no" }) };
      },
    });
    expect(wrapper.text()).toContain("The tool is missing");
    await press(wrapper, "Try again");
    expect(wrapper.text()).toContain("Let's Encrypt said no");
    expect(wrapper.text()).toContain("carry on with the self-signed certificate");
    await press(wrapper, "Continue without it");
    await vi.waitFor(() => {
      expect(router.currentRoute.value.path).toBe("/");
    });
  });
});

describe("JobProgress", () => {
  async function show(value: CertificateJob) {
    const { wrapper } = await mountWithApp(JobProgress, "/", { job: value, label: "Testing" });
    return wrapper;
  }

  it("says what is happening, step by step, in words as well as icons", async () => {
    const wrapper = await show(job("running"));
    expect(wrapper.get("output").text()).toBe("Adding the DNS record");
    expect(wrapper.text()).toContain("(done)");
    expect(wrapper.text()).toContain("(in progress)");
    expect(wrapper.text()).toContain("(not yet)");
    expect(wrapper.find("[role=alert]").exists()).toBe(false);
    expect(wrapper.find("details").exists()).toBe(true);
  });

  it("ends in Finished, or in Stopped with the reason", async () => {
    expect((await show(job("succeeded"))).get("output").text()).toBe("Finished");
    const failed = await show(
      job("failed", {
        error: "It broke",
        log: [],
        steps: [{ id: "keys", label: "Checking", state: "failed" }],
      }),
    );
    expect(failed.get("output").text()).toBe("Stopped");
    expect(failed.get("[role=alert]").text()).toBe("It broke");
    expect(failed.find("details").exists()).toBe(false);
    expect(failed.text()).toContain("(failed)");
  });

  it("has an empty line while nothing has started", async () => {
    const wrapper = await show(
      job("running", { steps: [{ id: "keys", label: "Checking", state: "waiting" }] }),
    );
    expect(wrapper.get("output").text()).toBe("");
  });
});
