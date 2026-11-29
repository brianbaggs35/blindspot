import type { Page } from "@playwright/test";
import { useTheme, violationsOf } from "./axe";
import { expect, test } from "./fixtures";
import { themes } from "./pages";

// The chat panel with the API faked: what the model says is made up here, so the page's own
// behaviour is what is checked: streaming, links to rows, the confirmation an action needs, and
// that it works in both themes from a phone to a desktop.
const PENTEST = "00000000-0000-7000-8000-0000000000a1";
const FINDING = "00000000-0000-7000-8000-0000000000f1";
const answer = {
  text: "One finding is open [F-1].",
  citations: [
    { id: "F-1", label: "F-1 Missing HSTS", href: `/pentests/${PENTEST}/findings/${FINDING}` },
  ],
  action: {
    kind: "pause_mission",
    label: "Pause Mission 1",
    reason: "You asked to pause it.",
    method: "POST",
    path: `/api/pentests/${PENTEST}/missions/m1/pause`,
    body: {},
  },
  tokens: 10,
  truncated: false,
};

function events(...parts: [string, unknown][]): string {
  return parts.map(([name, data]) => `event: ${name}\ndata: ${JSON.stringify(data)}\n\n`).join("");
}

async function fakeChat(page: Page) {
  await page.route("**/api/chat", (route) =>
    route.fulfill({
      status: 200,
      contentType: "text/event-stream",
      body: events(["delta", { text: "One finding is open [F-1]." }], ["done", answer]),
    }),
  );
}

async function openChat(page: Page) {
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Overview", level: 1 })).toBeVisible();
  await page.getByRole("button", { name: "Ask the assistant" }).click();
  await expect(page.getByRole("heading", { name: "Ask about your pentests" })).toBeVisible();
}

test.describe("the chat panel", () => {
  test("answers, links the rows it cites and asks before it acts", async ({ page }) => {
    await fakeChat(page);
    let paused = 0;
    await page.route(`**/api/pentests/${PENTEST}/missions/m1/pause`, (route) => {
      paused += 1;
      return route.fulfill({ status: 200, json: {} });
    });
    await openChat(page);
    await page.getByLabel("Your question").fill("Pause the mission");
    await page.getByRole("button", { name: "Send" }).click();
    await expect(page.getByRole("link", { name: "[F-1]" })).toHaveAttribute(
      "href",
      `/pentests/${PENTEST}/findings/${FINDING}`,
    );
    await expect(page.getByText("Pause Mission 1")).toBeVisible();
    expect(paused).toBe(0);
    await page.getByRole("button", { name: "Confirm" }).click();
    await expect(page.getByRole("status").filter({ hasText: "Done." })).toBeVisible();
    expect(paused).toBe(1);
  });

  test("shows an error as an alert and can start over", async ({ page }) => {
    await page.route("**/api/chat", (route) =>
      route.fulfill({
        status: 200,
        contentType: "text/event-stream",
        body: events([
          "error",
          { code: "model_failed", message: "The model did not answer. Try again." },
        ]),
      }),
    );
    await openChat(page);
    await page.getByLabel("Your question").fill("hello");
    await page.keyboard.press("Enter");
    await expect(page.getByRole("alert").filter({ hasText: "did not answer" })).toBeVisible();
    await page.getByRole("button", { name: "Start a new conversation" }).click();
    await expect(page.getByText("Ask which pentests exist")).toBeVisible();
  });

  for (const theme of themes) {
    for (const width of [320, 768, 1280]) {
      test(`has no overflow and no accessibility problem, ${theme} theme at ${String(width)}px`, async ({
        page,
      }) => {
        await useTheme(page, theme);
        await page.setViewportSize({ width, height: 900 });
        await fakeChat(page);
        await openChat(page);
        await page.getByLabel("Your question").fill("What is open?");
        await page.getByRole("button", { name: "Send" }).click();
        await expect(page.getByText("Pause Mission 1")).toBeVisible();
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
