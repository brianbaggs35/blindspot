import { violationsOf, useTheme } from "./axe";
import { expect, test } from "./fixtures";
import { themes } from "./pages";
import { busy } from "../tests/dashboard-fixtures";

// The overview with the API faked to a busy day: every card has something in it, so the layout and
// the colours are checked with real content, in both themes and from a phone to a desktop.
test.describe("the overview", () => {
  test.beforeEach(async ({ page }) => {
    await page.route("**/api/dashboard", (route) => route.fulfill({ json: busy }));
  });

  test("shows each card with its numbers", async ({ page }) => {
    await page.goto("/");
    await expect(page.getByRole("heading", { name: "Overview", level: 1 })).toBeVisible();
    await expect(page.locator("[data-test=open-total]")).toHaveText("4");
    await expect(page.locator("[data-test=coverage-overall]")).toHaveText("25%");
    await expect(page.locator("[data-test=month-cost]")).toHaveText("$12.50");
    await expect(page.getByRole("list", { name: "Open findings by severity" })).toContainText(
      "Critical",
    );
    await expect(page.getByRole("list", { name: "Approvals waiting" })).toContainText("sqlmap");
    await expect(page.getByRole("link", { name: "nmap cannot run" })).toHaveAttribute(
      "href",
      "/tools",
    );
    await expect(page.getByRole("list", { name: "Latest findings" })).toContainText(
      "SQL injection in search",
    );
  });

  for (const theme of themes) {
    for (const width of [320, 768, 1280]) {
      test(`has no overflow and no accessibility problem, ${theme} theme at ${String(width)}px`, async ({
        page,
      }) => {
        await useTheme(page, theme);
        await page.setViewportSize({ width, height: 900 });
        await page.goto("/");
        await expect(page.locator("[data-test=open-total]")).toBeVisible();
        const overflow = await page.evaluate(() => ({
          scroll: document.documentElement.scrollWidth,
          client: document.documentElement.clientWidth,
        }));
        expect(overflow.scroll).toBeLessThanOrEqual(overflow.client);
        expect(await violationsOf(page)).toEqual([]);
      });
    }
  }

  test("welcomes a first-time administrator", async ({ page }) => {
    await page.unroute("**/api/dashboard");
    await page.route("**/api/dashboard", (route) =>
      route.fulfill({
        json: { ...busy, pentests: { total: 0, draft: 0, active: 0 } },
      }),
    );
    await page.goto("/");
    await expect(page.locator("[data-test=welcome]")).toContainText("written permission");
    await page.getByRole("link", { name: "Create the first pentest" }).click();
    await expect(page.getByRole("heading", { name: "Pentests", level: 1 })).toBeVisible();
  });
});
