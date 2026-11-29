import { type Page } from "@playwright/test";
import { ADMIN_STATE } from "./accounts";
import { useTheme, violationsOf } from "./axe";
import { log4shell, dated, status, troubled, unknown } from "./data/cve";
import { expect, test } from "./fixtures";
import { uniqueName } from "./people";
import { themes } from "./pages";

// The CVE screens with the API's answers about CVEs faked (the public services are not reached
// from a test): what is shown for a CVE that is exploited, one that is old and one that is not
// known, and that both screens work in both themes from a phone to a desktop.
type Playwright = Parameters<Parameters<typeof test>[2]>[0]["playwright"];

async function fakeStatus(page: Page, body: unknown = status) {
  await page.route("**/api/cve/status", (route) => route.fulfill({ json: body }));
}

test.describe("the CVE data page", () => {
  test("shows the lists, the services and the key", async ({ page }) => {
    await fakeStatus(page);
    await page.goto("/cve");
    await expect(page.getByRole("heading", { name: "CVE data", level: 1 })).toBeVisible();
    await expect(page.getByRole("list", { name: "Downloaded lists" })).toContainText(
      "CISA Known Exploited Vulnerabilities",
    );
    await expect(page.locator("[data-test=service-NVD]")).toContainText("Available");
    await expect(page.locator("[data-test=key-state]")).toContainText("No NVD key is set");
  });

  test("says what is wrong when a list failed and a service is paused", async ({ page }) => {
    await fakeStatus(page, troubled);
    await page.goto("/cve");
    await expect(page.locator("[data-test=feed-error]")).toContainText("CISA KEV did not answer");
    await expect(page.locator("[data-test=service-NVD]")).toContainText("Paused");
    await expect(page.locator("[data-test=key-state]")).toContainText("ends in 5555");
  });

  test("downloads the lists now and sets the key", async ({ page }) => {
    await fakeStatus(page);
    await page.route("**/api/cve/refresh", (route) => route.fulfill({ json: troubled.feeds }));
    await page.route("**/api/cve/settings", (route) =>
      route.fulfill({ json: { ...status, nvd_key: true, nvd_key_last4: "5555" } }),
    );
    await page.goto("/cve");
    await page.getByRole("button", { name: "Download now" }).click();
    await expect(page.locator("[data-test=feed-error]")).toContainText("did not answer");
    await page.getByRole("button", { name: "NVD key" }).click();
    const dialog = page.getByRole("dialog");
    await dialog.getByLabel("API key").fill("11111111-2222-3333-4444-555555555555");
    await dialog.getByRole("button", { name: "Save" }).click();
    await expect(page.locator("[data-test=key-state]")).toContainText("ends in 5555");
  });

  test("looks a CVE up and finds the CVEs of a product and version", async ({ page }) => {
    await fakeStatus(page);
    await page.route("**/api/cve/CVE-2021-44228", (route) => route.fulfill({ json: log4shell }));
    await page.route("**/api/cve/match", (route) =>
      route.fulfill({ json: { cves: [log4shell, dated, unknown] } }),
    );
    await page.goto("/cve");
    await page.getByLabel("CVE id").fill("cve-2021-44228");
    await page.getByRole("button", { name: "Look up" }).click();
    await expect(page.locator("[data-test=cve-CVE-2021-44228] [data-test=kev]")).toHaveText(
      "Exploited in the wild",
    );
    await page.getByLabel("Product or package").fill("log4j");
    await page.getByLabel("Version", { exact: true }).fill("2.14.1");
    await page.getByRole("button", { name: "Find CVEs" }).click();
    await expect(page.getByRole("region", { name: "Matching CVEs" })).toContainText(
      "3 CVEs, the most worrying first.",
    );
    await expect(page.locator("[data-test=cve-CVE-2026-34480] [data-test=unknown]")).toContainText(
      "NVD did not answer",
    );
  });

  test("is in the menu", async ({ page }) => {
    await fakeStatus(page);
    await page.goto("/");
    await page.getByRole("link", { name: "CVE data" }).click();
    await expect(page).toHaveURL(/\/cve$/);
  });

  for (const theme of themes) {
    for (const width of [320, 768, 1280]) {
      test(`has no overflow and no accessibility problem, ${theme} theme at ${String(width)}px`, async ({
        page,
      }) => {
        await fakeStatus(page, troubled);
        await page.route("**/api/cve/match", (route) =>
          route.fulfill({ json: { cves: [log4shell, dated, unknown] } }),
        );
        await useTheme(page, theme);
        await page.setViewportSize({ width, height: 900 });
        await page.goto("/cve");
        await page.getByLabel("Product or package").fill("log4j");
        await page.getByLabel("Version", { exact: true }).fill("2.14.1");
        await page.getByRole("button", { name: "Find CVEs" }).click();
        await expect(page.locator("[data-test=cve-CVE-2021-44228]")).toBeVisible();
        const overflow = await page.evaluate(() => ({
          scroll: document.documentElement.scrollWidth,
          client: document.documentElement.clientWidth,
        }));
        expect(overflow.scroll).toBeLessThanOrEqual(overflow.client);
        expect(await violationsOf(page)).toEqual([]);
      });
    }
  }
});

/** Makes a pentest and a finding straight through the API; returns where the finding is. */
async function makeFinding(playwright: Playwright, baseURL: string | undefined) {
  const origin = new URL(baseURL ?? "").origin;
  const admin = await playwright.request.newContext({
    baseURL: origin,
    storageState: ADMIN_STATE,
    ignoreHTTPSErrors: true,
  });
  const headers = { Origin: origin };
  const made = await admin.post("/api/pentests", {
    headers,
    data: {
      name: uniqueName("cves"),
      methodology_id: "wstg",
      scope: { in_scope: ["https://shop.example.com"] },
    },
  });
  const { id } = (await made.json()) as { id: string };
  const written = await admin.post(`/api/pentests/${id}/findings`, {
    headers,
    data: { title: "Outdated Log4j", severity: "high" },
  });
  expect(written.status()).toBe(201);
  const finding = (await written.json()) as { id: string };
  await admin.dispose();
  return { id, fid: finding.id };
}

test.describe("the CVEs of a finding", () => {
  test("shows each CVE with its score, whether it is exploited and how old the data is", async ({
    page,
    playwright,
    baseURL,
  }) => {
    const { id, fid } = await makeFinding(playwright, baseURL);
    await page.route("**/findings/*/cves", (route) =>
      route.fulfill({ json: { cves: [log4shell, dated, unknown] } }),
    );
    await page.goto(`/pentests/${id}/findings/${fid}`);
    const section = page.getByRole("region", { name: "Known vulnerabilities" });
    await expect(section.locator("[data-test=cve-CVE-2021-44228] [data-test=cvss]")).toHaveText(
      "CVSS 10.0 · Critical",
    );
    await expect(section.locator("[data-test=cve-CVE-2021-44228] [data-test=kev]")).toBeVisible();
    await expect(section.locator("[data-test=cve-CVE-2021-45046] [data-test=stale]")).toHaveText(
      "Out of date",
    );
    await expect(section.locator("[data-test=cve-CVE-2021-45046] [data-test=notes]")).toContainText(
      "3 days ago",
    );
    await expect(
      section.locator("[data-test=cve-CVE-2026-34480] [data-test=unknown]"),
    ).toBeVisible();
  });

  test("sets the CVEs of the finding and says what is not an id", async ({
    page,
    playwright,
    baseURL,
  }) => {
    const { id, fid } = await makeFinding(playwright, baseURL);
    let saved: unknown = null;
    await page.route("**/findings/*/cves", async (route) => {
      if (route.request().method() === "PUT") {
        saved = route.request().postDataJSON();
        await route.fulfill({ json: { cves: [log4shell] } });
      } else {
        await route.fulfill({ json: { cves: [] } });
      }
    });
    await page.goto(`/pentests/${id}/findings/${fid}`);
    await expect(page.locator("[data-test=no-cves]")).toBeVisible();
    await page.getByRole("button", { name: "Set the CVEs" }).click();
    const dialog = page.getByRole("dialog");
    await dialog.getByLabel("CVE ids").fill("CVE-2021-44228 nope");
    await expect(dialog).toContainText("Not a CVE id: nope");
    await expect(dialog.getByRole("button", { name: "Save" })).toBeDisabled();
    await dialog.getByLabel("CVE ids").fill("cve-2021-44228");
    await dialog.getByRole("button", { name: "Save" }).click();
    await expect(page.locator("[data-test=cve-CVE-2021-44228]")).toBeVisible();
    expect(saved).toEqual({ ids: ["CVE-2021-44228"] });
  });

  for (const theme of themes) {
    for (const width of [320, 768, 1280]) {
      test(`has no overflow and no accessibility problem, ${theme} theme at ${String(width)}px`, async ({
        page,
        playwright,
        baseURL,
      }) => {
        const { id, fid } = await makeFinding(playwright, baseURL);
        await page.route("**/findings/*/cves", (route) =>
          route.fulfill({ json: { cves: [log4shell, dated, unknown] } }),
        );
        await useTheme(page, theme);
        await page.setViewportSize({ width, height: 900 });
        await page.goto(`/pentests/${id}/findings/${fid}`);
        await expect(page.locator("[data-test=cve-CVE-2021-44228]")).toBeVisible();
        const overflow = await page.evaluate(() => ({
          scroll: document.documentElement.scrollWidth,
          client: document.documentElement.clientWidth,
        }));
        expect(overflow.scroll).toBeLessThanOrEqual(overflow.client);
        expect(await violationsOf(page)).toEqual([]);
      });
    }
  }
});
