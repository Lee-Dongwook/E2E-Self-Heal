import { expect, test } from "@playwright/test";

test("rejects an incomplete receipt email", async ({ page }) => {
  await page.goto("/#/orders");
  await page.fill("#receipt-email", "ada");
  await page.click("#send-receipt");
  const error = page.locator("#receipt-error");
  await expect(error).toBeVisible();
});
