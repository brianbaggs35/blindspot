import { violationsOf, useTheme } from "./axe";
import { expect, test } from "./fixtures";
import { themes } from "./pages";
import { busy, empty } from "./data/usage";

// The usage page with the API faked to a busy month, so every part has content and the layout and
// colours are checked with it, in both themes and from a phone to a desktop.
test.describe("the AI usage page", () => {
  test.beforeEach(async ({ page }) => {
    await page.route("**/api/usage?days=30", (route) => route.fulfill({ json: busy }));
  });

  test("shows the numbers, the budgets and the breakdowns", async ({ page }) => {
    await page.goto("/usage");
    await expect(page.getByRole("heading", { name: "AI usage", level: 1 })).toBeVisible();
    await expect(page.locator("[data-test=kpi-cost]")).toHaveText("$3.50");
    await expect(page.locator("[data-test=kpi-cache]")).toHaveText("35%");
    await expect(page.getByRole("list", { name: "Provider budgets" })).toContainText("Over budget");
    await expect(page.locator("[data-test=budget-alert-over]").first()).toContainText(
      "calls to it are stopped",
    );
    await expect(page.getByRole("list", { name: "Estimated cost per day" })).toContainText(
      "Nov 29: $3.49, 9 calls",
    );
    await page.getByRole("button", { name: "Model" }).click();
    await expect(page.getByRole("table", { name: "Usage by model" })).toContainText("gpt-5");
    await page.getByRole("button", { name: "Pentest" }).click();
    await expect(page.getByRole("table", { name: "Usage by pentest" })).toContainText(
      "Acme web app",
    );
  });

  test("asks again for another range and offers the administrator a download", async ({ page }) => {
    await page.route("**/api/usage?days=7", (route) => route.fulfill({ json: empty }));
    await page.goto("/usage");
    await expect(page.getByRole("link", { name: "Export CSV" })).toHaveAttribute(
      "href",
      "/api/usage/export?days=30",
    );
    await page.getByRole("button", { name: "7 days" }).click();
    await expect(page.locator("[data-test=kpi-calls]")).toHaveText("0");
    await expect(page.getByRole("link", { name: "Export CSV" })).toHaveAttribute(
      "href",
      "/api/usage/export?days=7",
    );
  });

  test("is in the menu", async ({ page }) => {
    await page.goto("/");
    await page.getByRole("link", { name: "AI usage" }).click();
    await expect(page).toHaveURL(/\/usage$/);
  });

  for (const theme of themes) {
    for (const width of [320, 768, 1280]) {
      test(`has no overflow and no accessibility problem, ${theme} theme at ${String(width)}px`, async ({
        page,
      }) => {
        await useTheme(page, theme);
        await page.setViewportSize({ width, height: 900 });
        await page.goto("/usage");
        await expect(page.locator("[data-test=kpi-cost]")).toBeVisible();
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
