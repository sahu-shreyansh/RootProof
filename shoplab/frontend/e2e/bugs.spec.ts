import { expect, type Page, test } from "@playwright/test";

import { putInCart, signUp } from "./helpers";

const FLAGS = process.env.FLAGS_URL ?? "http://localhost:8002";

async function openCheckout(page: Page, on: boolean) {
  const switched = await page.request.put(`${FLAGS}/flags/B002`, { data: { enabled: on } });
  expect(switched.status()).toBe(200);
  await page.setViewportSize({ width: 390, height: 800 });
  await signUp(page);
  await putInCart(page, "p_mug", 1);
  await page.goto("/checkout");
  return page.getByRole("button", { name: "Place order" });
}

test.afterAll(async ({ request }) => {
  await request.post(`${FLAGS}/flags/reset`);
});

for (const on of [true, false]) {
  test(`B002 ${on ? "on" : "off"}: Place order on a narrow phone`, async ({ page }) => {
    const button = await openCheckout(page, on);
    await expect(button).toBeEnabled({ enabled: !on });
    await page.setViewportSize({ width: 399, height: 800 });
    await expect(button).toBeEnabled({ enabled: !on });
    await page.setViewportSize({ width: 400, height: 800 });
    await expect(button).toBeEnabled();
  });
}

test("the browser is told nothing about flags", async ({ page }) => {
  const received: Promise<{ type: string; body: string }>[] = [];
  page.on("response", (response) => {
    const type = response.request().resourceType();
    received.push(
      response.text().then(
        (body) => ({ type, body: `${response.url()}\n${body}` }),
        () => ({ type, body: response.url() }), // a redirect or an image has no text
      ),
    );
  });
  await openCheckout(page, true);
  await page.waitForLoadState("networkidle");

  const all = await Promise.all(received);
  expect(all.filter((r) => r.type === "script").length).toBeGreaterThan(0);
  expect(all.filter((r) => r.type === "document").length).toBeGreaterThan(0);
  for (const { body } of all) {
    expect(body).not.toMatch(/B00\d|\/flags\b|:8002|FLAGS_URL/);
  }
});
