import { flushPromises } from "@vue/test-utils";
import { afterEach, describe, expect, it, vi } from "vitest";
import { VSelect } from "vuetify/components";
import type { CertificateOverview, InstalledCertificate } from "../src/certificate";
import { formatWhen } from "../src/format";
import { POLL_MS } from "../src/setup";
import CertificateView from "../src/views/CertificateView.vue";
import { admin, mockApi, mountWithApp, type Handler } from "./helpers";
import { job, OPTIONS } from "./setup-fixtures";

const INSTALLED: InstalledCertificate = {
  host: "scan.example.com",
  provider: "ionos",
  email: "certs@example.com",
  issued_at: "2026-12-01T10:00:00Z",
  expires_at: "2027-03-01T10:00:00Z",
  days_left: 65,
};

function overview(extra: Partial<CertificateOverview> = {}): CertificateOverview {
  return {
    ...OPTIONS,
    installed: INSTALLED,
    renewal: {
      automatic: true,
      days_before: 30,
      next_at: "2027-01-30T10:00:00Z",
      min_days: 1,
      max_days: 60,
    },
    own_certificate: false,
    job: null,
    ...extra,
  };
}

type Mounted = Awaited<ReturnType<typeof mountWithApp>>["wrapper"];

async function open(shown: CertificateOverview, handlers: Record<string, Handler> = {}) {
  const api = mockApi({ "GET /api/certificates": { json: shown }, ...handlers });
  const mounted = await mountWithApp(CertificateView, "/certificate");
  await flushPromises();
  return { ...api, ...mounted };
}

function button(wrapper: Mounted, label: string) {
  const found = wrapper.findAll("button").find((one) => one.text() === label);
  if (!found) throw new Error(`no ${label} button`);
  return found;
}

function field(wrapper: Mounted, label: string) {
  const found = wrapper
    .findAll(".v-input")
    .find((one) => one.find("label").exists() && one.find("label").text() === label);
  if (!found) throw new Error(`no ${label} field`);
  return found.find("input");
}

// Lets one poll of a running job go out and its answer arrive.
async function poll(): Promise<void> {
  await vi.advanceTimersByTimeAsync(POLL_MS);
  await flushPromises();
}

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  document.body.innerHTML = "";
});

describe("the certificate page", () => {
  it("shows the installed certificate", async () => {
    const { wrapper } = await open(overview());
    const text = wrapper.text();
    expect(text).toContain("scan.example.com");
    expect(text).toContain("IONOS");
    expect(text).toContain("certs@example.com");
    expect(text).toContain(`${formatWhen(INSTALLED.expires_at)}. 65 days left.`);
    expect(wrapper.get('[data-test="next-renewal"]').text()).toBe(
      `Next renewal: ${formatWhen("2027-01-30T10:00:00Z")}.`,
    );
  });

  it.each([
    [1, "1 day left."],
    [-2, "It has expired."],
  ])("words %i days left", async (days, words) => {
    const { wrapper } = await open(overview({ installed: { ...INSTALLED, days_left: days } }));
    expect(wrapper.text()).toContain(words);
  });

  it("says when there is no certificate yet, and offers what the container was told", async () => {
    const { wrapper } = await open(overview({ installed: null }));
    expect(wrapper.text()).toContain("has not got a certificate from Let's Encrypt yet");
    expect(field(wrapper, "Host name for the certificate").element.value).toBe(
      "blindspot.example.com",
    );
    expect(field(wrapper, "Email for Let's Encrypt").element.value).toBe(admin.email);
    expect(wrapper.findAll("button").map((one) => one.text())).not.toContain("Renew now");
  });

  it("starts with the first provider when none is ready, and none when there are none", async () => {
    const waiting = OPTIONS.providers.map((one) => ({ ...one, ready: false }));
    const { wrapper } = await open(overview({ installed: null, providers: waiting }));
    expect(wrapper.text()).toContain("Make a key at: IONOS Developer Console");
    wrapper.unmount();
    const bare = await open(overview({ installed: null, providers: [] }));
    expect(bare.wrapper.text()).not.toContain("Make a key at");
  });

  it("warns about an owner's own certificate and a missing certificate tool", async () => {
    const { wrapper } = await open(overview({ own_certificate: true, available: false }));
    expect(wrapper.text()).toContain("Your own certificate is in the certs folder");
    expect(wrapper.text()).toContain("The certificate tool is not part of this installation");
    expect(button(wrapper, "Renew now").attributes("disabled")).toBeDefined();
    expect(button(wrapper, "Issue certificate").attributes("disabled")).toBeDefined();
  });

  it("cannot renew once the provider's keys are gone", async () => {
    const { wrapper } = await open(
      overview({ installed: { ...INSTALLED, provider: "cloudflare" } }),
    );
    expect(button(wrapper, "Renew now").attributes("disabled")).toBeDefined();
    expect(wrapper.text()).toContain("Renewing needs the keys for Cloudflare");
    expect(wrapper.text()).toContain("Still missing: CF_Token");
  });

  it("names a provider it no longer knows by its id", async () => {
    const { wrapper } = await open(overview({ installed: { ...INSTALLED, provider: "gone" } }));
    expect(wrapper.text()).toContain("gone");
    expect(button(wrapper, "Renew now").attributes("disabled")).toBeDefined();
  });

  it("issues a certificate and follows it to the end", async () => {
    vi.useFakeTimers();
    let loads = 0;
    const { wrapper, calls } = await open(overview({ installed: null }), {
      "GET /api/certificates": () => {
        loads += 1;
        return { json: overview({ installed: loads > 1 ? INSTALLED : null }) };
      },
      "POST /api/certificates/issue": { status: 202, json: job("running", { kind: "issue" }) },
      "GET /api/certificates/jobs/job-1": { json: job("succeeded", { kind: "issue" }) },
    });
    await field(wrapper, "Host name for the certificate").setValue(" Scan.Example.com ");
    await field(wrapper, "Email for Let's Encrypt").setValue("new@example.com");
    await wrapper.findAll("form")[0]?.trigger("submit");
    await flushPromises();
    expect(wrapper.text()).toContain("Adding the DNS record");
    expect(button(wrapper, "Issue certificate").attributes("disabled")).toBeDefined();
    await poll();
    expect(calls.find((one) => one.key === "POST /api/certificates/issue")?.body).toEqual({
      host: "scan.example.com",
      provider: "ionos",
      email: "new@example.com",
    });
    expect(loads).toBe(2);
    expect(wrapper.text()).toContain("The certificate is in place.");
    expect(wrapper.get(".v-alert a").attributes("href")).toBe("https://blindspot.example.com");
  });

  it("says an issued certificate waits behind the owner's own", async () => {
    const { wrapper } = await open(overview({ own_certificate: true }), {
      "POST /api/certificates/renew": { status: 202, json: job("succeeded", { kind: "renew" }) },
    });
    await button(wrapper, "Renew now").trigger("click");
    await flushPromises();
    expect(wrapper.text()).toContain("Your own certificate is still the one being served.");
  });

  it.each([
    ["a bad host name", "Host name for the certificate", "nope", "Use a host name in lower case"],
    ["a bad email", "Email for Let's Encrypt", "nobody", "Use an email address."],
  ])("does not send %s", async (_, label, value, words) => {
    const { wrapper, calls } = await open(overview());
    await field(wrapper, label).setValue(value);
    await wrapper.findAll("form")[0]?.trigger("submit");
    await flushPromises();
    expect(wrapper.text()).toContain(words);
    expect(button(wrapper, "Issue certificate").attributes("disabled")).toBeDefined();
    expect(calls).toHaveLength(1);
  });

  it("shows why a job was refused", async () => {
    const { wrapper } = await open(overview(), {
      "POST /api/certificates/renew": {
        status: 409,
        json: { code: "busy", title: "A certificate job is already running" },
      },
    });
    await button(wrapper, "Renew now").trigger("click");
    await flushPromises();
    expect(wrapper.text()).toContain("A certificate job is already running");
  });

  it("carries on following a job that was running when the page opened", async () => {
    vi.useFakeTimers();
    let asked = 0;
    const running = job("running", { kind: "renew" });
    const { wrapper } = await open(overview({ job: running }), {
      "GET /api/certificates/jobs/job-1": () => {
        asked += 1;
        return { status: 500, json: { title: "The server is busy" } };
      },
    });
    expect(wrapper.text()).toContain("Adding the DNS record");
    await poll();
    expect(asked).toBe(1);
    expect(wrapper.text()).toContain("The server is busy");
  });

  it("shows a failed job, but not one that already succeeded", async () => {
    const failed = job("failed", { kind: "renew", error: "The keys were refused." });
    const { wrapper } = await open(overview({ job: failed }));
    expect(wrapper.text()).toContain("The keys were refused.");
    wrapper.unmount();
    const fine = await open(overview({ job: job("succeeded", { kind: "issue" }) }));
    expect(fine.wrapper.text()).not.toContain("Adding the DNS record");
  });

  it("saves the renewal settings, and shows what the server makes of them", async () => {
    let saved = overview();
    const { wrapper, calls } = await open(overview(), {
      "GET /api/certificates": () => ({ json: saved }),
      "PUT /api/certificates/renewal": () => {
        saved = overview({
          renewal: { ...saved.renewal, days_before: 14, next_at: null },
        });
        return { json: saved.renewal };
      },
    });
    const save = () => button(wrapper, "Save");
    expect(save().attributes("disabled")).toBeDefined();
    await wrapper.findAll("form")[1]?.trigger("submit");
    await field(wrapper, "Days before it expires").setValue("14");
    await wrapper.findAll("form")[1]?.trigger("submit");
    await flushPromises();
    expect(calls.filter((one) => one.key === "PUT /api/certificates/renewal")).toEqual([
      { key: "PUT /api/certificates/renewal", body: { automatic: true, days_before: 14 } },
    ]);
    expect(wrapper.get('[data-test="next-renewal"]').text()).toBe("No renewal is planned.");
    expect(save().attributes("disabled")).toBeDefined();
  });

  it.each([
    ["an answer", new Response(JSON.stringify(overview({ installed: null })))],
    ["a failure", new Response(JSON.stringify({ title: "Too late" }), { status: 500 })],
  ])("drops %s that a newer load has overtaken", async (_, late) => {
    const { wrapper, fetchMock } = await open(overview(), {
      "PUT /api/certificates/renewal": { json: overview().renewal },
    });
    const answer = fetchMock.getMockImplementation();
    let release: (response: Response) => void = () => undefined;
    let held = false;
    fetchMock.mockImplementation((input, init) => {
      if (init?.method === "GET" && !held) {
        held = true;
        return new Promise<Response>((resolve) => (release = resolve));
      }
      return answer?.(input, init) ?? Promise.reject(new Error("no mock"));
    });
    for (const days of ["14", "10"]) {
      await field(wrapper, "Days before it expires").setValue(days);
      await wrapper.findAll("form")[1]?.trigger("submit");
      await flushPromises();
    }
    release(late);
    await flushPromises();
    expect(wrapper.text()).toContain("scan.example.com");
    expect(wrapper.text()).not.toContain("Too late");
  });

  it("keeps the page when a later load fails", async () => {
    let loads = 0;
    const { wrapper } = await open(overview(), {
      "GET /api/certificates": () => {
        loads += 1;
        return loads === 1
          ? { json: overview() }
          : { status: 500, json: { title: "Nothing to be had" } };
      },
      "PUT /api/certificates/renewal": { json: overview().renewal },
    });
    await field(wrapper, "Days before it expires").setValue("14");
    await wrapper.findAll("form")[1]?.trigger("submit");
    await flushPromises();
    expect(wrapper.text()).toContain("this may be out of date: Nothing to be had");
    expect(wrapper.text()).toContain("Current certificate");
  });

  it("shows what another provider needs when it is picked", async () => {
    const { wrapper } = await open(overview({ installed: null }));
    wrapper.findComponent(VSelect).vm.$emit("update:modelValue", "cloudflare");
    await flushPromises();
    expect(wrapper.text()).toContain("Still missing: CF_Token");
    expect(button(wrapper, "Issue certificate").attributes("disabled")).toBeDefined();
  });

  it("leaves the email empty for an account that has none", async () => {
    mockApi({ "GET /api/certificates": { json: overview({ installed: null }) } });
    const user = { ...admin, email: null };
    const { wrapper } = await mountWithApp(CertificateView, "/certificate", {}, { user });
    await flushPromises();
    expect(field(wrapper, "Email for Let's Encrypt").element.value).toBe("");
  });

  it.each(["0", "61", "2.5"])("refuses %s days", async (value) => {
    const { wrapper } = await open(overview());
    await field(wrapper, "Days before it expires").setValue(value);
    expect(wrapper.text()).toContain("Use a whole number from 1 to 60.");
    expect(button(wrapper, "Save").attributes("disabled")).toBeDefined();
  });

  it("switches renewing off, and says when that cannot be saved", async () => {
    const { wrapper } = await open(overview(), {
      "PUT /api/certificates/renewal": { status: 500, json: { title: "Could not save" } },
    });
    await wrapper.get('input[type="checkbox"]').setValue(false);
    expect(field(wrapper, "Days before it expires").attributes("disabled")).toBeDefined();
    await wrapper.findAll("form")[1]?.trigger("submit");
    await flushPromises();
    expect(wrapper.text()).toContain("Could not save");
  });

  it("offers to try again when it cannot load", async () => {
    let loads = 0;
    const { wrapper } = await open(overview(), {
      "GET /api/certificates": () => {
        loads += 1;
        return loads === 1
          ? { status: 500, json: { title: "Nothing to be had" } }
          : { json: overview() };
      },
    });
    expect(wrapper.text()).toContain("The certificate could not be loaded");
    await button(wrapper, "Try again").trigger("click");
    await flushPromises();
    expect(wrapper.text()).toContain("Current certificate");
  });
});
