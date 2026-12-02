import { type Page } from "@playwright/test";
import { expect, test } from "./fixtures";
import { axeResults } from "./axe";
import { axeSweep } from "./axe-sweep";
import { openFreshPentest, pentestPageLinksTo, type Playwright } from "./make-pentest";

const SCOPE = "https://shop.example.com";

async function open(page: Page, id: string, name: string) {
  await page.goto(`/pentests/${id}/reports`);
  await expect(page.getByRole("heading", { name: `Reports: ${name}`, level: 1 })).toBeVisible();
}

async function write(page: Page, title: string) {
  await page.getByRole("button", { name: "Write a report" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Title").fill(title);
  await dialog.getByRole("button", { name: "Add the report" }).click();
  await expect(page.getByText("Report added.")).toBeVisible();
}

// Opens a fresh pentest's (empty) reports list, writes its first report, and opens it.
async function writeFirst(
  page: Page,
  playwright: Playwright,
  baseURL: string | undefined,
  prefix: string,
  title: string,
) {
  await openFreshPentest(page, playwright, baseURL, prefix, open);
  await expect(page.getByText("No reports yet")).toBeVisible();
  await write(page, title);
  await page.getByRole("link", { name: title }).click();
}

test.describe("Pentest reports (administrator)", () => {
  test("writes a report, generates a version, and previews and exports it", async ({
    page,
    playwright,
    baseURL,
  }) => {
    await writeFirst(page, playwright, baseURL, "reports", "Autumn pentest report");
    await expect(
      page.getByRole("heading", { name: "Autumn pentest report", level: 1 }),
    ).toBeVisible();
    await expect(page.getByText("No version has been generated yet.")).toBeVisible();

    await page.getByRole("button", { name: "Generate a new version" }).click();
    await expect(page.getByText("Version generated.")).toBeVisible();
    await expect(page.getByText("In scope")).toBeVisible();
    await expect(page.getByText(SCOPE)).toBeVisible();

    const exports = page.getByRole("link", { name: /^(JSON|Markdown|HTML|PDF)$/ });
    await expect(exports).toHaveCount(4);
    const reportId = new URL(page.url()).pathname.split("/").pop() ?? "";
    const formats: [string, string][] = [
      ["JSON", "json"],
      ["Markdown", "markdown"],
      ["HTML", "html"],
      ["PDF", "pdf"],
    ];
    for (const [label, format] of formats) {
      const href = await page.getByRole("link", { name: label }).getAttribute("href");
      expect(href).toBe(`/api/reports/${reportId}/versions/1/export?format=${format}`);
    }
  });

  test("deletes a report after asking", async ({ page, playwright, baseURL }) => {
    const { name } = await openFreshPentest(page, playwright, baseURL, "delete", open);
    await write(page, "Report to delete");

    await page.getByRole("link", { name: "Report to delete" }).click();
    await page.getByRole("button", { name: "Delete" }).click();
    await expect(page.getByText("This cannot be undone.")).toBeVisible();
    await page.getByRole("dialog").getByRole("button", { name: "Delete" }).click();
    await expect(page.getByRole("heading", { name: `Reports: ${name}`, level: 1 })).toBeVisible();
    await expect(page.getByText("No reports yet")).toBeVisible();
  });

  test("the pentest page links to the reports", async ({ page, playwright, baseURL }) => {
    await pentestPageLinksTo(
      page,
      playwright,
      baseURL,
      "reports",
      "Open the reports",
      (name) => `Reports: ${name}`,
    );
  });

  axeSweep(
    "the list and the report have nothing new for axe",
    async ({ page, playwright, baseURL }) => {
      await openFreshPentest(page, playwright, baseURL, "axe", open);
      await write(page, "Axe report");
      const list = await axeResults(page);
      expect(list.violations.map((one) => one.id)).toEqual([]);

      await page.getByRole("link", { name: "Axe report" }).click();
      await expect(page.getByRole("heading", { name: "Axe report", level: 1 })).toBeVisible();
      await page.getByRole("button", { name: "Generate a new version" }).click();
      await expect(page.getByText("Version generated.")).toBeVisible();
      const detail = await axeResults(page);
      expect(detail.violations.map((one) => one.id)).toEqual([]);
    },
  );
});
