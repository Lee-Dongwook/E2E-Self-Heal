import { expect, test } from "@playwright/test";

test("previews the delivery notes", async ({ page }) => {
  await page.goto("/#/orders");
  await page.fill(".order-notes > textarea", "Leave at the door");
  await expect(page.locator("#order-notes-preview")).toHaveText("Leave at the door");
});
