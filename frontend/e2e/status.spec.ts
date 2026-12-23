import { expect, test } from "./fixtures";

test.describe("the status page", () => {
  test("is in the menu and shows each part and the versions", async ({ page }) => {
    await page.goto("/");
    await page.getByRole("link", { name: "Status" }).click();
    await expect(page.getByRole("heading", { name: "Status", level: 1 })).toBeVisible();
    const parts = page.getByRole("list", { name: "Parts" });
    await expect(parts.getByRole("heading", { name: "Database" })).toBeVisible();
    await expect(parts.getByRole("heading", { name: "Agents" })).toBeVisible();
    await expect(page.getByRole("rowheader", { name: "PostgreSQL" })).toBeVisible();

    await page.getByRole("button", { name: "Check again" }).click();
    await expect(page.getByRole("rowheader", { name: "Python" })).toBeVisible();
  });
});
