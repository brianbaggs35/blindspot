import type { Page } from "@playwright/test";
import { violationsOf, useTheme } from "./axe";
import { expect, test } from "./fixtures";
import { themes } from "./pages";

// The certificate page with the certificate API faked: asking Let's Encrypt for a real one needs a
// domain and its DNS provider's keys.
test.describe("the HTTPS certificate page", () => {
  const overview = {
    host: "blindspot.example.com",
    https_port: 443,
    available: true,
    providers: [
      {
        id: "ionos",
        label: "IONOS",
        where: "IONOS Developer Console",
        ready: true,
        variables: [
          { name: "IONOS_PREFIX", label: "API key prefix", required: true, set: true },
          { name: "IONOS_SECRET", label: "API key secret", required: true, set: true },
        ],
      },
    ],
    installed: null,
    renewal: { automatic: true, days_before: 30, next_at: null, min_days: 1, max_days: 60 },
    own_certificate: false,
    job: null,
  };

  const installed = {
    host: "blindspot.example.com",
    provider: "ionos",
    email: "certs@example.com",
    issued_at: "2026-12-01T10:00:00Z",
    expires_at: "2027-03-01T10:00:00Z",
    days_left: 65,
  };

  function job(status: string) {
    const done = status === "succeeded";
    return {
      id: "job-1",
      kind: "issue",
      host: "blindspot.example.com",
      provider: "ionos",
      status,
      percent: done ? 100 : 40,
      steps: [{ id: "record", label: "Adding the DNS record", state: done ? "done" : "running" }],
      log: ["Adding TXT value: abc"],
      error: null,
    };
  }

  // The test administrator has no email address, so Let's Encrypt's is typed.
  async function issue(page: Page) {
    await page.getByLabel("Email for Let's Encrypt").fill("certs@example.com");
    await page.getByRole("button", { name: "Issue certificate" }).click();
    await expect(page.getByText("The certificate is in place.")).toBeVisible();
  }

  async function mockCertificates(page: Page) {
    let issued = false;
    let renewal = overview.renewal;
    await page.route("**/api/certificates", (route) =>
      route.fulfill({ json: { ...overview, renewal, installed: issued ? installed : null } }),
    );
    await page.route("**/api/certificates/issue", (route) =>
      route.fulfill({ status: 202, json: job("running") }),
    );
    await page.route("**/api/certificates/jobs/job-1", (route) => {
      issued = true;
      return route.fulfill({ json: job("succeeded") });
    });
    await page.route("**/api/certificates/renewal", (route) => {
      renewal = { ...renewal, days_before: 14 };
      return route.fulfill({ json: renewal });
    });
  }

  test("issues a certificate and saves the renewal settings", async ({ page }) => {
    await mockCertificates(page);
    await page.goto("/certificate");
    await expect(page.getByRole("heading", { name: "HTTPS certificate", level: 1 })).toBeVisible();
    await expect(page.getByText("has not got a certificate")).toBeVisible();

    await issue(page);
    await expect(page.getByRole("button", { name: "Renew now" })).toBeEnabled();

    await page.getByLabel("Days before it expires").fill("14");
    await page.getByRole("button", { name: "Save" }).click();
    await expect(page.getByRole("button", { name: "Save" })).toBeDisabled();
  });

  test("is linked from the status page", async ({ page }) => {
    await page.goto("/status");
    await page.getByRole("link", { name: "Open HTTPS certificate" }).click();
    await expect(page.getByRole("heading", { name: "HTTPS certificate", level: 1 })).toBeVisible();
  });

  for (const theme of themes) {
    test(`has no accessibility problems in the ${theme} theme`, async ({ page }) => {
      await useTheme(page, theme);
      await mockCertificates(page);
      await page.goto("/certificate");
      await issue(page);
      expect(await violationsOf(page)).toEqual([]);
    });
  }
});
