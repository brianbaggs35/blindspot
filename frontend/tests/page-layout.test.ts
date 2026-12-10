import { describe, expect, it } from "vitest";

// A page must be wrapped in a container (a `v-container`, or `AuthCard`, which is one), or its
// content has no room between it and the menu or the edge of the window.
const sources = import.meta.glob<string>("../src/views/*View.vue", {
  query: "?raw",
  import: "default",
  eager: true,
});
const pages = Object.entries(sources);

function templateRoot(source: string): string {
  const start = source.indexOf("<template>");
  return source.slice(start + "<template>".length).trimStart();
}

describe("every page view", () => {
  it("finds the views", () => {
    expect(pages.length).toBeGreaterThan(20);
  });

  it.each(pages)("%s starts in a container", (_path, source) => {
    expect(templateRoot(source)).toMatch(/^<(v-container|AuthCard)[\s>]/);
  });
});
