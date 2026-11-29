import type { Page } from "@playwright/test";
import { SIGNED_OUT } from "./accounts";
import { violationsOf, useTheme } from "./axe";
import { expect, test } from "./fixtures";
import { openSetup } from "./open-page";
import { alertOn, PASSWORD } from "./people";
import { themes } from "./pages";
import { pickOption } from "./vuetify";

// The wizard's HTTPS step with the API faked: the keys of one provider are in the environment, the
// other's are not; a check runs, then the real certificate is requested once the account exists.
test.describe("the setup wizard's HTTPS step", () => {
  test.use({ storageState: SIGNED_OUT });

  const options = {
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
      {
        id: "cloudflare",
        label: "Cloudflare",
        where: "Cloudflare dashboard",
        ready: false,
        variables: [{ name: "CF_Token", label: "API token", required: true, set: false }],
      },
    ],
  };

  function job(status: string, kind: string, percent: number) {
    const done = status === "succeeded";
    return {
      id: "job-1",
      kind,
      host: "blindspot.example.com",
      provider: "ionos",
      status,
      percent,
      steps: [
        { id: "keys", label: "Checking the DNS provider's keys", state: "done" },
        { id: "record", label: "Adding the DNS record", state: done ? "done" : "running" },
        {
          id: "wait",
          label: "Waiting for the DNS record to appear",
          state: done ? "done" : "waiting",
        },
      ],
      log: ["Adding TXT value: abc"],
      error: null,
    };
  }

  async function mockApi(page: Page) {
    let checks = 0;
    await page.route("**/api/setup/check", (route) => route.fulfill({ json: options }));
    await page.route("**/api/setup/tls/verify", (route) =>
      route.fulfill({ status: 202, json: job("running", "verify", 40) }),
    );
    await page.route("**/api/setup/tls/status", (route) => {
      checks += 1;
      return route.fulfill({
        json: checks < 2 ? job("running", "verify", 60) : job("succeeded", "verify", 100),
      });
    });
    await page.route("**/api/auth/setup", (route) =>
      route.fulfill({
        json: {
          id: "00000000-0000-7000-8000-000000000009",
          username: "first",
          display_name: "First",
          email: "first@example.com",
          role: "admin",
          is_active: true,
          last_sign_in_at: null,
          created_at: "2026-11-23T00:00:00Z",
          terms_accepted: true,
        },
      }),
    );
    await page.route("**/api/certificates/issue", (route) =>
      route.fulfill({ status: 202, json: job("running", "issue", 30) }),
    );
    await page.route("**/api/certificates/jobs/job-1", (route) =>
      route.fulfill({ json: job("succeeded", "issue", 100) }),
    );
  }

  async function toTheHttpsStep(page: Page) {
    await openSetup(page);
    await page.getByLabel("Setup code").fill("BLND-TEST-CODE-0001");
    await page.getByRole("button", { name: "Continue" }).click();
    await page.getByLabel("Username").fill("first");
    await page.getByLabel("Email").fill("first@example.com");
    await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
    await page.getByLabel("Type the password again").fill(PASSWORD);
    await page.getByRole("button", { name: "Continue" }).click();
  }

  test("tests the keys, then gets the certificate after the account is made", async ({ page }) => {
    await mockApi(page);
    await toTheHttpsStep(page);
    await page.getByLabel("A free certificate from Let's Encrypt, so browsers trust it").check();
    await expect(page.getByLabel("Host name for the certificate")).toHaveValue(
      "blindspot.example.com",
    );
    const keys = page.getByRole("list", { name: "Keys in the environment" });
    await expect(keys).toContainText("IONOS_SECRET");
    await expect(keys).toContainText("found");
    await expect(page.getByRole("button", { name: "Continue" })).toBeDisabled();

    await page.getByRole("button", { name: "Test the keys with Let's Encrypt" }).click();
    await expect(page.getByText("Adding the DNS record (in progress)")).toBeVisible();
    await expect(page.getByText("The keys work for blindspot.example.com.")).toBeVisible();

    await page.getByRole("button", { name: "Continue" }).click();
    await expect(
      page.getByText("A Let's Encrypt certificate for blindspot.example.com"),
    ).toBeVisible();
    await page.getByRole("button", { name: "Create the administrator" }).click();

    await expect(page.getByRole("heading", { name: "Getting your certificate" })).toBeVisible();
    await expect(page.getByRole("link", { name: "https://blindspot.example.com" })).toBeVisible();
    await page.getByRole("button", { name: "Continue" }).click();
    await expect(page.getByRole("heading", { name: "Overview", level: 1 })).toBeVisible();
  });

  test("a provider whose keys are missing cannot be tested", async ({ page }) => {
    await mockApi(page);
    await toTheHttpsStep(page);
    await page.getByLabel("A free certificate from Let's Encrypt, so browsers trust it").check();
    await pickOption(page, page, "Where your DNS is hosted", /Cloudflare/);
    await expect(page.getByText("Still missing: CF_Token")).toBeVisible();
    await expect(
      page.getByRole("button", { name: "Test the keys with Let's Encrypt" }),
    ).toBeDisabled();
  });

  test("a refused test shows why", async ({ page }) => {
    await mockApi(page);
    await page.route("**/api/setup/tls/verify", (route) =>
      route.fulfill({
        status: 409,
        contentType: "application/problem+json",
        json: { code: "busy", title: "A certificate job is already running" },
      }),
    );
    await toTheHttpsStep(page);
    await page.getByLabel("A free certificate from Let's Encrypt, so browsers trust it").check();
    await page.getByRole("button", { name: "Test the keys with Let's Encrypt" }).click();
    await expect(alertOn(page)).toContainText("already running");
  });

  for (const theme of themes) {
    test(`has no accessibility problems in the ${theme} theme`, async ({ page }) => {
      await useTheme(page, theme);
      await mockApi(page);
      await toTheHttpsStep(page);
      await page.getByLabel("A free certificate from Let's Encrypt, so browsers trust it").check();
      await page.getByRole("button", { name: "Test the keys with Let's Encrypt" }).click();
      await expect(page.getByText("The keys work for blindspot.example.com.")).toBeVisible();
      expect(await violationsOf(page)).toEqual([]);
    });
  }
});
