import { describe, expect, it } from "vitest";
import {
  askCheck,
  askIssue,
  checkCode,
  isHostName,
  looksLikeEmail,
  missingVariables,
  secureAddress,
  startCheck,
  startIssue,
} from "../src/setup";
import { OPTIONS, job } from "./setup-fixtures";
import { mockApi } from "./helpers";

describe("host names and addresses", () => {
  it.each([
    ["blindspot.example.com", true],
    ["a.b", true],
    ["localhost", false],
    ["Example.com", false],
    ["192.168.0.1", false],
    ["-a.example.com", false],
    ["a-.example.com", false],
    ["a..example.com", false],
    ["exa mple.com", false],
    [`${"a".repeat(64)}.com`, false],
    [`${"a.".repeat(130)}com`, false],
  ])("%s is a certificate name: %s", (host, ok) => {
    expect(isHostName(host)).toBe(ok);
  });

  it.each([
    ["a@b.co", true],
    [" a@b.co ", true],
    ["a@b", false],
    ["@b.co", false],
    ["a@@b.co", false],
    ["a b@b.co", false],
    ["a@b..co", false],
    ["a", false],
  ])("%s looks like an email address: %s", (value, ok) => {
    expect(looksLikeEmail(value)).toBe(ok);
  });

  it("writes the address people use, with the port only when it is not 443", () => {
    expect(secureAddress("a.example.com", 443)).toBe("https://a.example.com");
    expect(secureAddress("a.example.com", 8443)).toBe("https://a.example.com:8443");
  });

  it("lists the required variables a provider still lacks", () => {
    const [ionos, cloudflare] = OPTIONS.providers.map((one) => missingVariables(one));
    expect(ionos).toEqual([]);
    expect(cloudflare).toEqual(["CF_Token"]);
  });
});

describe("the API calls", () => {
  it("send the code, the host, the provider and the email, and ask about jobs", async () => {
    const { calls } = mockApi({
      "POST /api/setup/check": { json: OPTIONS },
      "POST /api/setup/tls/verify": { json: job("running") },
      "POST /api/setup/tls/status": { json: job("succeeded") },
      "POST /api/certificates/issue": { json: job("running", { kind: "issue" }) },
      "GET /api/certificates/jobs/job-1": { json: job("succeeded", { kind: "issue" }) },
    });
    expect((await checkCode("BLND-1")).host).toBe("blindspot.example.com");
    expect((await startCheck("BLND-1", "h.example.com", "ionos", "a@b.co")).status).toBe("running");
    expect((await askCheck("BLND-1", "job-1")).status).toBe("succeeded");
    expect((await startIssue("h.example.com", "ionos")).kind).toBe("issue");
    expect((await askIssue("job-1")).status).toBe("succeeded");
    expect(calls.map((call) => call.body)).toEqual([
      { setup_code: "BLND-1" },
      { setup_code: "BLND-1", host: "h.example.com", provider: "ionos", email: "a@b.co" },
      { setup_code: "BLND-1", job_id: "job-1" },
      { host: "h.example.com", provider: "ionos" },
      undefined,
    ]);
  });
});
