import { expect, test } from "@playwright/test";

test("confirms the order from the review dialog", async ({ page }) => {
  await page.goto("/#/orders");
  await page.click("#review-order");
  await page.getByRole("button", { name: "Confirm" }).click();
  await expect(page.locator("#order-review-status")).toHaveText("Order confirmed");
});
