import { expect, type Page, test } from "@playwright/test";

import { putInCart, signUp } from "./helpers";

const PAGES = [
  { path: "/", heading: "All products" },
  { path: "/cart", heading: "Your cart" },
  { path: "/checkout", heading: "Checkout" },
];

async function expectHeaderToFit(page: Page, width: number, when: string) {
  const sideways = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
  expect(sideways, `${when}: the page scrolls sideways`).toBe(0);

  // The button can run into the margin before the page starts to scroll.
  const button = await page.getByRole("button", { name: "Search", exact: true }).boundingBox();
  expect(button!.x + button!.width, `${when}: Search button`).toBeLessThanOrEqual(width - 16);
}

for (const width of [320, 360, 390]) {
  test(`pages don't scroll sideways at ${width} px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 800 });
    await signUp(page);
    await putInCart(page, "p_mug", 1);

    for (const { path, heading } of PAGES) {
      await page.goto(path);
      await expect(page.getByRole("heading", { name: heading, level: 1 })).toBeVisible();
      await expect(page.getByRole("link", { name: "Cart (1)" })).toBeVisible();
      await expectHeaderToFit(page, width, path);

      // The search box's natural width depends on the system font, and the test image's is
      // narrow. Larger text stands in for the wider fonts of real phones and desktops.
      await page.addStyleTag({ content: '[role="search"] * { font-size: 1.5rem }' });
      await expectHeaderToFit(page, width, `${path} with a wider search box`);
    }
  });
}
