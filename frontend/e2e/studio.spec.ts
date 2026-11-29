import { type Page } from "@playwright/test";
import { ADMIN_STATE } from "./accounts";
import { useTheme } from "./axe";
import { expect, test } from "./fixtures";
import { uniqueName } from "./people";
import { themes } from "./pages";
import { pickOption } from "./vuetify";

const SCOPE = "https://shop.example.com";
const HEADERS_TEST = "WSTG-CONF-07";

type Playwright = Parameters<Parameters<typeof test>[2]>[0]["playwright"];

/** A pentest made straight through the API, so a setting for it touches nothing else. */
async function pentest(playwright: Playwright, baseURL: string | undefined, name: string) {
  const origin = new URL(baseURL ?? "").origin;
  const admin = await playwright.request.newContext({
    baseURL: origin,
    storageState: ADMIN_STATE,
    ignoreHTTPSErrors: true,
  });
  const made = await admin.post("/api/pentests", {
    headers: { Origin: origin },
    data: { name, methodology_id: "wstg", scope: { in_scope: [SCOPE] } },
  });
  expect(made.status()).toBe(201);
  const { id } = (await made.json()) as { id: string };
  await admin.dispose();
  return id;
}

async function openStudio(page: Page, id: string) {
  await page.goto(`/agents/studio?kind=test&ref=${HEADERS_TEST}&methodology=wstg&pentest=${id}`);
  await expect(page.getByRole("heading", { name: "Agent Studio", level: 1 })).toBeVisible();
  await expect(page.getByText("Asks a model")).toBeVisible();
}

test.describe("Agent Studio (administrator)", () => {
  test("shows what a test agent is programmed with and where each value comes from", async ({
    page,
    playwright,
    baseURL,
  }) => {
    const id = await pentest(playwright, baseURL, uniqueName("Studio read"));
    await openStudio(page, id);
    await expect(page.getByText("Asks a model")).toBeVisible();
    await expect(page.getByRole("table", { name: "Tools this agent may ask for" })).toBeVisible();
    await expect(page.getByText("What it must answer with")).toBeVisible();
    await page.getByRole("tab", { name: "Settings" }).click();
    await expect(page.getByRole("table", { name: "Effective settings" })).toContainText(
      "Steps for the test",
    );
  });

  test("narrows a pentest's agents after a review, then compares and rolls back the versions", async ({
    page,
    playwright,
    baseURL,
  }) => {
    const id = await pentest(playwright, baseURL, uniqueName("Studio narrow"));
    await openStudio(page, id);
    await page.getByRole("tab", { name: "Settings" }).click();
    await pickOption(page.locator("main"), page, "Level", /One pentest/);
    await expect(page.getByText("Settings for one pentest")).toBeVisible();

    const steps = page.getByLabel("Steps for the test", { exact: true });
    await expect(page.getByRole("button", { name: "Save as a new version" })).toBeDisabled();
    await steps.fill("4");
    await expect(page.getByRole("button", { name: "Save as a new version" })).toBeDisabled();
    await page.getByRole("button", { name: "Review the change" }).click();
    await expect(page.getByText("Steps for the test: Not set → 4")).toBeVisible();
    await page.getByRole("button", { name: "Save as a new version" }).click();
    await expect(page.getByText("The setting was saved as a new version.")).toBeVisible();

    await page.getByRole("tab", { name: "Versions" }).click();
    await expect(page.getByText("Version 1")).toBeVisible();
    await expect(page.getByText("In force", { exact: true })).toBeVisible();

    await page.getByRole("tab", { name: "Settings" }).click();
    await page.getByLabel("Steps for the test", { exact: true }).fill("2");
    await page.getByRole("button", { name: "Review the change" }).click();
    await expect(page.getByText("Steps for the test: 4 → 2")).toBeVisible();
    await page.getByRole("button", { name: "Save as a new version" }).click();
    await expect(page.getByText("The setting was saved as a new version.")).toBeVisible();

    await page.getByRole("tab", { name: "Versions" }).click();
    await page.locator(".v-field", { has: page.getByLabel("From", { exact: true }) }).click();
    await page
      .getByRole("listbox", { name: "From" })
      .getByRole("option", { name: "Version 1" })
      .click();
    await page.locator(".v-field", { has: page.getByLabel("To", { exact: true }) }).click();
    await page
      .getByRole("listbox", { name: "To" })
      .getByRole("option", { name: "Version 2" })
      .click();
    await expect(page.getByText("Steps for the test: 4 → 2")).toBeVisible();

    await page.getByRole("button", { name: "Roll back to version 1" }).click();
    await page.getByRole("dialog").getByRole("button", { name: "Roll back" }).click();
    await expect(page.getByText("Version 1 is in force again, as a new version.")).toBeVisible();
    await expect(page.getByText("Copy of version 1")).toBeVisible();
  });

  test("refuses a setting that would widen the agent, without saving it", async ({
    page,
    playwright,
    baseURL,
  }) => {
    const id = await pentest(playwright, baseURL, uniqueName("Studio refuse"));
    await openStudio(page, id);
    await page.getByRole("tab", { name: "Settings" }).click();
    await pickOption(page.locator("main"), page, "Level", /One pentest/);
    await page.getByLabel("Steps for the test", { exact: true }).fill("9999");
    await page.getByRole("button", { name: "Review the change" }).click();
    await expect(page.getByRole("alert").first()).toBeVisible();
    await expect(page.getByRole("button", { name: "Save as a new version" })).toBeDisabled();
  });

  test("shows the first request of an agent on a pentest without calling a model", async ({
    page,
    playwright,
    baseURL,
  }) => {
    const id = await pentest(playwright, baseURL, uniqueName("Studio dry"));
    await openStudio(page, id);
    await page.getByRole("tab", { name: "Dry run" }).click();
    await pickOption(page.locator("main"), page, "Pentest", /Studio dry/);
    await page.getByRole("button", { name: "Show the first request" }).click();
    await expect(page.getByText("This is the first request of a fresh mission.")).toBeVisible();
    await expect(page.getByRole("heading", { name: "First request" })).toBeVisible();
  });

  for (const theme of themes) {
    test(`fits a phone with no overflow, ${theme} theme`, async ({ page, playwright, baseURL }) => {
      const id = await pentest(playwright, baseURL, uniqueName("Studio phone"));
      await useTheme(page, theme);
      await page.setViewportSize({ width: 320, height: 800 });
      await openStudio(page, id);
      const overflow = await page.evaluate(() => ({
        scroll: document.documentElement.scrollWidth,
        client: document.documentElement.clientWidth,
      }));
      expect(overflow.scroll).toBeLessThanOrEqual(overflow.client);
    });
  }
});
