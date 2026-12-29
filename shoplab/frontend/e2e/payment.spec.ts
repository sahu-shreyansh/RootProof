import { expect, test } from "@playwright/test";

import { fillAddress, putInCart, signUp } from "./helpers";

const PAYMENTS = process.env.PAYMENTS_URL ?? "http://localhost:8001";

test.afterEach(async ({ request }) => {
  expect((await request.post(`${PAYMENTS}/config/reset`)).ok()).toBe(true);
});

for (const [mode, message] of [
  ["decline", "Your payment was declined. You haven't been charged."],
  [
    "timeout",
    "We couldn't reach the payment provider. Your cart is saved, so please try again.",
  ],
]) {
  test(`payment ${mode}: says what happened, keeps the cart, and can be retried`, async ({
    page,
    request,
  }) => {
    await signUp(page);
    await putInCart(page, "p_mug", 2);
    // The delay leaves time to see the disabled button.
    const config = { mode, delay_ms: 1000 };
    expect((await request.put(`${PAYMENTS}/config`, { data: config })).ok()).toBe(true);

    await page.goto("/checkout");
    await fillAddress(page);
    await page.getByRole("button", { name: "Place order" }).click();
    await expect(page.getByRole("button", { name: "Placing your order…" })).toBeDisabled();
    await expect(page.getByRole("main").getByRole("alert")).toHaveText(message, {
      timeout: 15_000,
    });
    await expect(page.getByRole("link", { name: "Cart (2)" })).toBeVisible();

    await request.post(`${PAYMENTS}/config/reset`);
    await page.getByRole("button", { name: "Place order" }).click();
    await expect(page).toHaveURL(/\/orders\/o_/);
    await page.getByRole("link", { name: "Orders", exact: true }).click();
    await expect(page.getByRole("main").getByRole("listitem")).toHaveCount(2);
    await expect(page.getByText("Payment failed")).toBeVisible();
  });
}
