import { expect, test } from "@playwright/test";

import { fillAddress, newEmail, PASSWORD, putInCart, signUp } from "./helpers";

for (const [size, viewport] of Object.entries({
  desktop: { width: 1280, height: 800 },
  mobile: { width: 375, height: 700 },
})) {
  test.describe(size, () => {
    test.use({ viewport });

    test("a new customer signs up, finds a product, buys it and sees it confirmed", async ({
      page,
    }) => {
      test.setTimeout(90_000);
      await page.goto("/sign-up");
      await page.getByLabel("Name").fill("Meera Iyer");
      await page.getByLabel("Email").fill(newEmail());
      await page.getByLabel(/^Password/).fill(PASSWORD);
      await page.getByRole("button", { name: "Create account" }).click();
      await expect(page).toHaveURL("/");

      await page.getByLabel("Search products").fill("mug");
      await page.getByRole("button", { name: "Search" }).click();
      await page.getByRole("link", { name: /Stoneware mug/ }).click();
      await page.getByLabel("Quantity").fill("2");
      await page.getByRole("button", { name: "Add to cart" }).click();
      await page.getByRole("link", { name: "View cart" }).click();
      await page.getByRole("link", { name: "Checkout" }).click();
      await fillAddress(page);
      await page.getByRole("button", { name: "Place order" }).click();

      await expect(page).toHaveURL(/\/orders\/o_\w+$/);
      const id = page.url().split("/").pop()!;
      await expect(page.getByText("Thank you. Your order is confirmed.")).toBeVisible({
        timeout: 60_000,
      });
      await expect(page.getByRole("link", { name: "Cart (0)" })).toBeVisible();

      await page.getByRole("link", { name: "Orders", exact: true }).click();
      const row = page.getByRole("main").getByRole("listitem").filter({ hasText: id });
      await expect(row).toContainText("Confirmed");
      await expect(row).toContainText("₹898");
    });
  });
}

test("a coupon works in any letter case, and a wrong one says so", async ({ page }) => {
  await signUp(page);
  await putInCart(page, "p_mug", 1);
  await page.goto("/checkout");
  const summary = page.getByRole("region", { name: "Order summary" });

  await page.getByLabel("Coupon").fill("NOPE");
  await page.getByRole("button", { name: "Apply" }).click();
  await expect(summary.getByRole("alert")).toHaveText("This coupon isn't valid.");

  await page.getByLabel("Coupon").fill("welcome10");
  await page.getByRole("button", { name: "Apply" }).click();
  await expect(summary).toContainText("Coupon WELCOME10");
  await expect(summary).toContainText("₹404.10");
  await expect(summary.getByRole("alert")).toHaveCount(0);

  await fillAddress(page);
  await page.getByRole("button", { name: "Place order" }).click();
  await expect(page).toHaveURL(/\/orders\/o_/);
  await expect(page.getByText("₹404.10")).toBeVisible();
});

test("order history is newest first", async ({ page }) => {
  await signUp(page);
  await page.goto("/orders");
  await expect(page.getByRole("heading", { name: "No orders yet" })).toBeVisible();

  const ids: string[] = [];
  for (const product of ["p_mug", "p_notebook"]) {
    await putInCart(page, product, 1);
    const response = await page.request.post("/api/orders", {
      data: { shipping_name: "Meera Iyer", shipping_address: "12 Lake Road, Pune" },
    });
    expect(response.status()).toBe(201);
    ids.push((await response.json()).id);
  }
  await page.reload();
  const links = page.getByRole("main").getByRole("listitem").getByRole("link");
  await expect(links).toHaveText(ids.reverse());
});

const ORDER = {
  id: "o_test",
  status: "pending",
  payment_status: "paid",
  total: 44900,
  subtotal: 44900,
  discount: 0,
  coupon_code: null,
  created_at: "2026-12-29T06:00:00Z",
  shipping_name: "Meera Iyer",
  shipping_address: "12 Lake Road, Pune",
  items: [{ product_id: "p_mug", name: "Stoneware mug", unit_price: 44900, quantity: 1 }],
};

test("a pending order says when it is slow, then shows how it ended", async ({ page }) => {
  let order = ORDER;
  await page.clock.install();
  await page.route("**/api/orders/o_test", (route) => route.fulfill({ json: order }));
  await page.goto("/orders/o_test");
  await expect(page.getByText("We're confirming your order.")).toBeVisible();
  await expect(page.getByText("taking longer than usual")).toHaveCount(0);

  await page.clock.fastForward(61_000);
  await expect(page.getByText("taking longer than usual")).toBeVisible();

  order = { ...ORDER, status: "cancelled", payment_status: "refunded" };
  await page.clock.fastForward(11_000);
  await expect(page.getByText("Cancelled, refunded")).toBeVisible();
  await expect(page.getByText("Your payment has been refunded.")).toBeVisible();
});

test("an unclear answer at checkout doesn't invite a second order", async ({ page }) => {
  await signUp(page);
  await putInCart(page, "p_mug", 1);
  await page.route("**/api/orders", (route) => route.abort());
  await page.goto("/checkout");
  await fillAddress(page);
  await page.getByRole("button", { name: "Place order" }).click();
  await expect(page.getByRole("main").getByRole("alert")).toContainText("check your orders");
});
