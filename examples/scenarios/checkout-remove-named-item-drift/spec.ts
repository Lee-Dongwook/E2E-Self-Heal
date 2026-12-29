import { expect, test } from "@playwright/test";

test("removes the desk lamp from the cart", async ({ page }) => {
  await page.goto("/#/checkout");
  await page.click('li:has-text("Desk Lamp") .remove-item');
  await expect(page.locator("#cart-count")).toHaveText("1 item");
});
