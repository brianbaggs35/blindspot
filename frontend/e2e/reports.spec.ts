import { type Page } from "@playwright/test";
import { expect, test } from "./fixtures";
import { axeResults, useTheme } from "./axe";
import { makeThroughApi } from "./make-pentest";
import { uniqueName } from "./people";
import { themes } from "./pages";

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

test.describe("Pentest reports (administrator)", () => {
  test("writes a report, generates a version, and previews and exports it", async ({
    page,
    playwright,
    baseURL,
  }) => {
    const name = uniqueName("reports");
    const id = await makeThroughApi(playwright, baseURL, name);
    await open(page, id, name);
    await expect(page.getByText("No reports yet")).toBeVisible();

    await write(page, "Autumn pentest report");
    await page.getByRole("link", { name: "Autumn pentest report" }).click();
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
    const name = uniqueName("delete");
    const id = await makeThroughApi(playwright, baseURL, name);
    await open(page, id, name);
    await write(page, "Report to delete");

    await page.getByRole("link", { name: "Report to delete" }).click();
    await page.getByRole("button", { name: "Delete" }).click();
    await expect(page.getByText("This cannot be undone.")).toBeVisible();
    await page.getByRole("dialog").getByRole("button", { name: "Delete" }).click();
    await expect(page.getByRole("heading", { name: `Reports: ${name}`, level: 1 })).toBeVisible();
    await expect(page.getByText("No reports yet")).toBeVisible();
  });

  test("the pentest page links to the reports", async ({ page, playwright, baseURL }) => {
    const name = uniqueName("link");
    const id = await makeThroughApi(playwright, baseURL, name);
    await page.goto(`/pentests/${id}`);
    await expect(page.getByText("No reports yet.")).toBeVisible();
    await page.getByRole("link", { name: "Open the reports" }).click();
    await expect(page.getByRole("heading", { name: `Reports: ${name}`, level: 1 })).toBeVisible();
  });

  for (const theme of themes) {
    for (const width of [390, 1280]) {
      test(`the list and the report have nothing new for axe (${theme}, ${String(width)}px)`, async ({
        page,
        playwright,
        baseURL,
      }) => {
        const name = uniqueName("axe");
        const id = await makeThroughApi(playwright, baseURL, name);
        await useTheme(page, theme);
        await page.setViewportSize({ width, height: 800 });
        await open(page, id, name);
        await write(page, "Axe report");
        const list = await axeResults(page);
        expect(list.violations.map((one) => one.id)).toEqual([]);

        await page.getByRole("link", { name: "Axe report" }).click();
        await expect(page.getByRole("heading", { name: "Axe report", level: 1 })).toBeVisible();
        await page.getByRole("button", { name: "Generate a new version" }).click();
        await expect(page.getByText("Version generated.")).toBeVisible();
        const detail = await axeResults(page);
        expect(detail.violations.map((one) => one.id)).toEqual([]);
        const overflow = await page.evaluate(
          () => document.documentElement.scrollWidth > document.documentElement.clientWidth,
        );
        expect(overflow).toBe(false);
      });
    }
  }
});
