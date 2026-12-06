import { expect, test } from "@playwright/test";

test("chooses express shipping", async ({ page }) => {
  await page.goto("/#/orders");
  await page.click("[data-v-1a2b3c]");
  await expect(page.locator("#shipping-method")).toHaveText("Express");
});
