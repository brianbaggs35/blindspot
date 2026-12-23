import { expect, test } from "./fixtures";

const WSTG = "OWASP Web Security Testing Guide";

// Turning a methodology off takes it out of the list every new pentest offers, for the whole
// installation. The playwright config runs this file after everything else, on its own, so no
// other spec is creating a pentest while the methodology is off.
test.describe("Methodologies (exclusive)", () => {
  test.describe.configure({ mode: "serial" });

  test("turns the methodology off and on again", async ({ page }) => {
    await page.goto("/methodologies");
    const toggle = page.getByLabel("Offer this methodology for new pentests");
    await expect(toggle).toBeChecked();
    await page.getByText("Offer this methodology for new pentests").click();
    await expect(page.getByText(`${WSTG} is off.`)).toBeVisible();
    await expect(toggle).not.toBeChecked();
    await page.getByText("Offer this methodology for new pentests").click();
    await expect(page.getByText(`${WSTG} is on.`)).toBeVisible();
    await expect(toggle).toBeChecked();
  });

  // The order is the whole installation's too, so it is changed here and put back.
  test("changes the order the agents work in and puts it back", async ({ page }) => {
    await page.goto("/methodologies");
    await page.getByRole("button", { name: "Execution order" }).click();
    const dialog = page.getByRole("dialog", { name: `Execution order of ${WSTG}` });
    await expect(dialog.getByText("This is the checklist's order.")).toBeVisible();
    await expect(dialog.getByRole("button", { name: "Save this order" })).toBeDisabled();

    await dialog.getByRole("button", { name: "Move Information Gathering later" }).click();
    await dialog.getByRole("button", { name: "Save this order" }).click();
    await expect(page.getByText(`The order for ${WSTG} is saved.`)).toBeVisible();
    await expect(dialog.getByText("This is not the checklist's own order.")).toBeVisible();
    await expect(dialog.getByRole("listitem").first()).toContainText("WSTG-CONF");

    await dialog.getByRole("button", { name: "Use the checklist's order" }).click();
    await expect(dialog.getByText("This is the checklist's order.")).toBeVisible();
    await expect(dialog.getByRole("listitem").first()).toContainText("WSTG-INFO");
    await dialog.getByRole("button", { name: "Close" }).click();
    await expect(dialog).toBeHidden();
  });
});
