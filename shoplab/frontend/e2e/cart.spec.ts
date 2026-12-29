import { expect, test } from "@playwright/test";

import { PASSWORD, putInCart, signUp } from "./helpers";

test("a signed-out visitor signs in and comes back to the product", async ({ page }) => {
  const email = await signUp(page);
  await page.context().clearCookies();

  await page.goto("/products/p_mug");
  await page.getByRole("button", { name: "Add to cart" }).click();
  await expect(page).toHaveURL(/\/sign-in\?next=/);
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("main").getByRole("button", { name: "Sign in" }).click();
  await expect(page).toHaveURL(/\/products\/p_mug$/);

  await page.getByRole("button", { name: "Add to cart" }).click();
  await expect(page.getByRole("link", { name: "Cart (1)" })).toBeVisible();
});

test("add, change and remove items, with the right count and total", async ({ page }) => {
  await signUp(page);
  await putInCart(page, "p_notebook", 1);
  await page.goto("/products/p_mug");
  await page.getByLabel("Quantity").fill("2");
  await page.getByRole("button", { name: "Add to cart" }).click();
  await expect(page.getByRole("link", { name: "Cart (3)" })).toBeVisible();
  // Adding again adds to what is there.
  await page.getByRole("button", { name: "Add to cart" }).click();
  await expect(page.getByRole("link", { name: "Cart (5)" })).toBeVisible();

  await page.getByRole("link", { name: "View cart" }).click();
  const mug = page.getByRole("main").getByRole("listitem").filter({ hasText: "Stoneware mug" });
  await mug.getByLabel("Quantity of Stoneware mug").fill("12");
  await mug.getByRole("button", { name: "Update" }).click();
  await expect(mug).toContainText("₹5,388");
  await expect(page.getByText("Total ₹5,787")).toBeVisible();
  await expect(page.getByRole("link", { name: "Cart (13)" })).toBeVisible();

  await mug.getByRole("button", { name: "Remove Stoneware mug" }).click();
  await expect(page.getByText("Total ₹399")).toBeVisible();
  await page.getByRole("button", { name: "Remove Dotted notebook" }).click();
  await expect(page.getByRole("heading", { name: "Your cart is empty" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Cart (0)" })).toBeVisible();
});

test("asking for more than is in stock says how many are left", async ({ page }) => {
  await signUp(page);
  await putInCart(page, "p_clock", 1);
  await page.goto("/cart");
  await page.getByLabel("Quantity of Wall clock").fill("50");
  await page.getByRole("button", { name: "Update" }).click();
  await expect(page.getByRole("main").getByRole("alert")).toHaveText(/^Only \d+ left in stock\.$/);
  await expect(page.getByText("Total ₹1,499")).toBeVisible();
});

test("the cart asks a signed-out visitor to sign in", async ({ page }) => {
  await page.goto("/cart");
  await expect(page.getByRole("heading", { name: "Please sign in" })).toBeVisible();
});
