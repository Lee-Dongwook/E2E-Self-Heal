import { expect, test } from "@playwright/test";

test("applies the promotion", async ({ page }) => {
  await page.goto("/#/orders");
  await page.click(".promo-apply");
  await expect(page.locator("#promo-status")).toHaveText("Applied");
});
