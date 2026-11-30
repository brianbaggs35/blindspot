import { gzipSync } from "node:zlib";
import { ADMIN_STATE } from "./accounts";
import { expect, test } from "./fixtures";
import { useTheme, violationsOf } from "./axe";
import { themes } from "./pages";
import { uniqueName } from "./people";
import { pickOption } from "./vuetify";

const SCOPE = "https://shop.example.com";

// What Semgrep prints for one match, with the matched code left out (the app never keeps it).
const SEMGREP = JSON.stringify({
  version: "1.0",
  errors: [],
  results: [
    {
      check_id: "python.lang.security.audit.formatted-sql-query",
      path: "shop/db.py",
      start: { line: 3, col: 5 },
      end: { line: 3, col: 40 },
      extra: {
        message: "SQL is built from a string",
        severity: "ERROR",
        metadata: { cwe: ["CWE-89: SQL Injection"], confidence: "HIGH" },
      },
    },
  ],
});

/** One file as a tar entry (ustar): a 512-byte header, then the bytes padded to a whole block. */
function tarEntry(path: string, text: string): Buffer {
  const body = Buffer.from(text);
  const header = Buffer.alloc(512);
  header.write(path, 0, "utf8");
  header.write("0000644\0", 100);
  header.write("0000000\0", 108);
  header.write("0000000\0", 116);
  header.write(`${body.length.toString(8).padStart(11, "0")}\0`, 124);
  header.write("00000000000\0", 136);
  header.write("        ", 148); // the checksum counts these as spaces
  header.write("0", 156);
  header.write("ustar\0", 257);
  header.write("00", 263);
  const sum = header.reduce((total, byte) => total + byte, 0);
  header.write(`${sum.toString(8).padStart(6, "0")}\0 `, 148);
  return Buffer.concat([header, body, Buffer.alloc((512 - (body.length % 512)) % 512)]);
}

/** A small tar.gz of a project folder, the way a repository download comes. */
function archive(): Buffer {
  const code = [
    "import sqlite3",
    "def find(name):",
    '    return sqlite3.connect("x").execute("select * from t where n=" + name)',
    'API_KEY = "AKIAIOSFODNN7EXAMPLE"',
    "",
  ].join("\n");
  return gzipSync(Buffer.concat([tarEntry("shop/shop/db.py", code), Buffer.alloc(1024)]));
}

type Playwright = Parameters<Parameters<typeof test>[2]>[0]["playwright"];

async function whiteBox(playwright: Playwright, baseURL: string | undefined, name: string) {
  const origin = new URL(baseURL ?? "").origin;
  const admin = await playwright.request.newContext({
    baseURL: origin,
    storageState: ADMIN_STATE,
    ignoreHTTPSErrors: true,
  });
  const made = await admin.post("/api/pentests", {
    headers: { Origin: origin },
    data: { name, methodology_id: "wstg", box: "white", scope: { in_scope: [SCOPE] } },
  });
  expect(made.status()).toBe(201);
  const { id } = (await made.json()) as { id: string };
  await admin.dispose();
  return id;
}

test.describe("Source code for a white-box pentest (administrator)", () => {
  test("imports the code, keeps the AI switch off until asked, and shows the code at a finding", async ({
    page,
    playwright,
    baseURL,
  }) => {
    const name = uniqueName("white");
    const id = await whiteBox(playwright, baseURL, name);
    await page.goto(`/pentests/${id}`);
    await expect(page.getByRole("heading", { name, level: 1 })).toBeVisible();
    await expect(page.getByText("Source code", { exact: true })).toBeVisible();

    await page.locator(`input[type=file][accept*=".zip"]`).setInputFiles({
      name: "shop.tar.gz",
      mimeType: "application/gzip",
      buffer: archive(),
    });
    await page.getByRole("button", { name: "Import", exact: true }).click();
    await expect(page.getByText("The code was imported.")).toBeVisible();
    await expect(page.getByText(/shop\.tar\.gz · 1 file/)).toBeVisible();
    await expect(page.getByText("Mostly Python.")).toBeVisible();
    await expect(
      page.getByText(/Off\. The AI only hears where a tool found something/),
    ).toBeVisible();
    const sharing = page.getByLabel("Let pieces of the code go to the AI");
    await expect(sharing).not.toBeChecked();

    await page.locator("label", { hasText: "Let pieces of the code go to the AI" }).click();
    const ask = page.getByRole("dialog");
    await expect(ask.getByText(/Only turn this on if the client has agreed/)).toBeVisible();
    await ask.getByRole("button", { name: "Cancel" }).click();
    await expect(sharing).not.toBeChecked();

    await page.goto(`/pentests/${id}/results`);
    await page.getByRole("button", { name: "Import output" }).click();
    const dialog = page.getByRole("dialog");
    await pickOption(dialog, page, "Which tool made it", /Semgrep/);
    await dialog.getByLabel("Output").fill(SEMGREP);
    await dialog.getByRole("button", { name: "Import" }).click();
    await expect(page.getByText("Output imported.")).toBeVisible();

    await page.getByRole("link", { name: /Imported semgrep json output/ }).click();
    await expect(page.getByText("shop/db.py:3").first()).toBeVisible();
    await page.getByRole("button", { name: "View code" }).click();
    const code = page.getByRole("dialog", { name: "The code at this place" });
    await expect(code.getByText("shop/db.py:3")).toBeVisible();
    await expect(code.getByText("import sqlite3")).toBeVisible();
    await expect(
      code.getByText("Something here looked like a secret, so it is hidden."),
    ).toBeVisible();
    await expect(code.getByText(/\[redacted\]/)).toBeVisible();
    await expect(code.getByText("AKIAIOSFODNN7EXAMPLE")).toHaveCount(0);
    await code.getByRole("button", { name: "Close" }).click();

    await page.goto(`/pentests/${id}`);
    await page.getByRole("button", { name: "Remove the code" }).click();
    await page.getByRole("dialog").getByRole("button", { name: "Remove" }).click();
    await expect(page.getByText("The code was removed.")).toBeVisible();
  });

  test("refuses something that is not an archive", async ({ page, playwright, baseURL }) => {
    const id = await whiteBox(playwright, baseURL, uniqueName("white-bad"));
    await page.goto(`/pentests/${id}`);
    await page.locator(`input[type=file][accept*=".zip"]`).setInputFiles({
      name: "notes.txt",
      mimeType: "text/plain",
      buffer: Buffer.from("this is only text"),
    });
    await page.getByRole("button", { name: "Import", exact: true }).click();
    await expect(page.getByText(/The file must be a zip or a tar archive/)).toBeVisible();
  });

  for (const theme of themes) {
    test(`has nothing new for axe, ${theme} theme, with code imported`, async ({
      page,
      playwright,
      baseURL,
    }) => {
      const id = await whiteBox(playwright, baseURL, uniqueName(`white-axe-${theme}`));
      await useTheme(page, theme);
      await page.goto(`/pentests/${id}`);
      await page.locator(`input[type=file][accept*=".zip"]`).setInputFiles({
        name: "shop.tar.gz",
        mimeType: "application/gzip",
        buffer: archive(),
      });
      await page.getByRole("button", { name: "Import", exact: true }).click();
      await expect(page.getByText("The code was imported.")).toBeVisible();
      expect(await violationsOf(page)).toEqual([]);
    });
  }
});
