import { expect, test } from "@playwright/test";

test("adds gift wrap", async ({ page }) => {
  await page.goto("/#/orders");
  await page.click("#gift-wrap");
  await expect(page.locator("#gift-wrap-status")).toHaveText("Added");
});
