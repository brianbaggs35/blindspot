import type { Page } from "@playwright/test";
import { useTheme } from "./axe";
import { expect, test } from "./fixtures";
import { themes, type Theme } from "./pages";
import type { Playwright } from "./make-pentest";

const WIDTHS = [390, 1280] as const;

/** Runs `body` once per theme x width in the small axe matrix every feature spec checks against,
 * and fails if the page scrolls horizontally at that size. `body` does the feature-specific setup
 * and its own axe/assertion checks; this only owns the theme/width matrix and the overflow check. */
export function axeSweep(
  label: string,
  body: (
    fixtures: { page: Page; playwright: Playwright; baseURL: string | undefined },
    theme: Theme,
    width: number,
  ) => Promise<void>,
): void {
  for (const theme of themes) {
    for (const width of WIDTHS) {
      test(`${label} (${theme}, ${String(width)}px)`, async ({ page, playwright, baseURL }) => {
        await useTheme(page, theme);
        await page.setViewportSize({ width, height: 800 });
        await body({ page, playwright, baseURL }, theme, width);
        const overflow = await page.evaluate(
          () => document.documentElement.scrollWidth > document.documentElement.clientWidth,
        );
        expect(overflow).toBe(false);
      });
    }
  }
}
