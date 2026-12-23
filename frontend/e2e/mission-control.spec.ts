import type { Page } from "@playwright/test";
import { violationsOf, useTheme } from "./axe";
import { expect, test } from "./fixtures";
import { themes } from "./pages";
import { MISSION, PENTEST, events, mission, pentest, steps, stream, tasks } from "./data/mission";

const BASE = `**/api/pentests/${PENTEST}/missions/${MISSION}`;
const PAGE = `/pentests/${PENTEST}/missions/${MISSION}`;

// Mission control with the API faked to a mission in the middle of its work, so every part has
// content and the layout and colours are checked with it. `ending` is what the event stream says
// last: nothing (it drops), or how the mission ended.
async function fake(page: Page, options: { ending?: string; killSwitch?: boolean } = {}) {
  const seen = { posts: [] as string[], puts: [] as string[], streams: 0 };
  let killSwitch = options.killSwitch ?? false;
  await page.route(`**/api/pentests/${PENTEST}`, (route) => route.fulfill({ json: pentest }));
  await page.route(BASE, (route) => route.fulfill({ json: { mission, tasks } }));
  await page.route(`${BASE}/steps`, (route) => route.fulfill({ json: { steps } }));
  await page.route("**/api/tools/policy", (route) =>
    route.fulfill({ json: { kill_switch: killSwitch, defaults: [], grants: [] } }),
  );
  await page.route(`${BASE}/steps/*/*`, (route) => {
    seen.posts.push(new URL(route.request().url()).pathname.split("/").slice(-3).join("/"));
    return route.fulfill({ json: {} });
  });
  await page.route("**/api/tools/policy/kill-switch", (route) => {
    const on = (route.request().postDataJSON() as { on: boolean }).on;
    seen.puts.push(String(on));
    killSwitch = on;
    return route.fulfill({ json: { on } });
  });
  await page.route("**/api/events/missions/**", (route) => {
    seen.streams++;
    // The first answer is cut short when the test wants to see a reconnection.
    const ending = options.ending === undefined || seen.streams > 1 ? "completed" : undefined;
    return route.fulfill({
      headers: { "Content-Type": "text/event-stream", "Cache-Control": "no-store" },
      body: stream(events, ending),
    });
  });
  return seen;
}

test.describe("mission control", () => {
  test("shows what the mission is doing and what it has used", async ({ page }) => {
    await fake(page);
    await page.goto(PAGE);
    await expect(page.getByRole("heading", { name: "Mission control", level: 1 })).toBeVisible();
    await expect(page.getByText("A mission on Acme web app")).toBeVisible();
    await expect(page.locator("[data-test=status]")).toHaveText("Running");
    await expect(page.locator("[data-test=meter-tokens]")).toContainText(
      "850,000 of 1,000,000 (85%)",
    );
    await expect(page.getByRole("heading", { name: "Information gathering" })).toBeVisible();
    await expect(
      page.getByRole("list", { name: "Tests in Information gathering" }).getByText("WSTG-INFO-02"),
    ).toBeVisible();
    await expect(page.locator("[data-test=headline]")).toContainText("1 of 2 tests done");
    await expect(page.locator("[data-test=doing]")).toContainText("WSTG-INFO-02");
    await expect(page.getByRole("table")).toContainText("port_scan");
    await expect(page.locator("[data-test=approvals]")).toContainText(
      "Fingerprint the web server: port_scan",
    );
    await expect(page.getByRole("list", { name: "Mission activity, newest first" })).toContainText(
      "Mission started: 2 tests to run, 0 skipped.",
    );
  });

  test("approves a step the agents are waiting on", async ({ page }) => {
    const seen = await fake(page);
    await page.goto(PAGE);
    const approve = page.getByRole("button", { name: "Approve step 2" });
    await expect(approve).toBeEnabled();
    await approve.click();
    await expect
      .poll(() => seen.posts)
      .toEqual(["steps/00000000-0000-7000-8000-0000000000f2/approve"]);
  });

  test("says when the stream ended and the mission is over, and when it had to reconnect", async ({
    page,
  }) => {
    const seen = await fake(page, { ending: "dropped" });
    await page.goto(PAGE);
    await expect(page.locator("[data-test=link]")).toHaveText("Finished", { timeout: 10_000 });
    expect(seen.streams).toBe(2);
  });

  test("stops every tool after asking, and says the kill switch is on", async ({ page }) => {
    const seen = await fake(page);
    await page.goto(PAGE);
    await page.getByRole("button", { name: "Kill switch" }).click();
    const dialog = page.getByRole("dialog", { name: "Stop every tool now?" });
    await expect(dialog).toBeVisible();
    expect(seen.puts).toEqual([]);
    await dialog.getByRole("button", { name: "Stop every tool" }).click();
    await expect(page.locator("[data-test=kill-switch-on]")).toContainText("No tool runs");
    expect(seen.puts).toEqual(["true"]);
  });

  for (const theme of themes) {
    for (const width of [320, 768, 1280]) {
      test(`has no overflow and no accessibility problem, ${theme} theme at ${String(width)}px`, async ({
        page,
      }) => {
        await fake(page, { killSwitch: true });
        await useTheme(page, theme);
        await page.setViewportSize({ width, height: 900 });
        await page.goto(PAGE);
        await expect(page.locator("[data-test=status]")).toBeVisible();
        await expect(page.locator("[data-test=link]")).toHaveText("Finished");
        const overflow = await page.evaluate(() => ({
          scroll: document.documentElement.scrollWidth,
          client: document.documentElement.clientWidth,
        }));
        expect(overflow.scroll).toBeLessThanOrEqual(overflow.client);
        expect(await violationsOf(page)).toEqual([]);
      });
    }
  }

  for (const theme of themes) {
    test(`shows a finished category to review and carries on once approved, ${theme} theme`, async ({
      page,
    }) => {
      await fake(page);
      let waiting = true;
      const held = tasks.map((one) =>
        one.kind === "category"
          ? { ...one, status: "done", outcome: { findings: 0, review: "waiting" } }
          : one,
      );
      await page.route(BASE, (route) =>
        route.fulfill({
          json: waiting
            ? { mission: { ...mission, status: "paused", review: "WSTG-INFO" }, tasks: held }
            : { mission, tasks },
        }),
      );
      await page.route(`${BASE}/review/approve`, (route) => {
        waiting = false;
        return route.fulfill({ json: mission });
      });
      await useTheme(page, theme);
      await page.setViewportSize({ width: 390, height: 900 });
      await page.goto(PAGE);
      const review = page.locator("[data-test=review]");
      await expect(review).toContainText("Review WSTG-INFO");
      await expect(review).toContainText("0 findings from 2 tests.");
      await expect(page.locator("[data-test=headline]")).toContainText(
        "Review WSTG-INFO to carry on",
      );
      await expect(page.getByRole("button", { name: "Resume" })).toHaveCount(0);
      expect(await violationsOf(page)).toEqual([]);
      const approve = review.getByRole("button", { name: "Approve and continue" });
      await approve.click();
      await expect(review).toHaveCount(0);
    });
  }
});
