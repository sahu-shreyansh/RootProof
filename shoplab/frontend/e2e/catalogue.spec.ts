import { expect, test } from "@playwright/test";

test("search finds a product and opens its page", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "All products" })).toBeVisible();

  await page.getByLabel("Search products").fill("MUG");
  await page.getByRole("button", { name: "Search" }).click();
  await expect(page).toHaveURL(/\?q=MUG$/);
  await expect(page.getByRole("heading", { name: "Results for “MUG”" })).toBeVisible();
  await expect(page.getByRole("main").getByRole("listitem")).toHaveCount(1);

  await page.getByRole("link", { name: /Stoneware mug/ }).click();
  await expect(page).toHaveURL(/\/products\/p_mug$/);
  await expect(page.getByRole("heading", { name: "Stoneware mug" })).toBeVisible();
  await expect(page.getByText("₹449", { exact: true })).toBeVisible();
  await expect(page.getByText("Holds 350 ml. Dishwasher safe.")).toBeVisible();
});

test("a search with no results says so and leads back", async ({ page }) => {
  await page.goto("/?q=100%25");
  await expect(page.getByRole("heading", { name: "No products match “100%”" })).toBeVisible();
  await expect(page.getByLabel("Search products")).toHaveValue("100%");
  await page.getByRole("link", { name: "see all products" }).click();
  await expect(page.getByRole("heading", { name: "All products" })).toBeVisible();
  await expect(page.getByLabel("Search products")).toHaveValue("");
});

test("an unknown product shows the API's message", async ({ page }) => {
  await page.goto("/products/p_nothing");
  await expect(page.getByRole("heading", { name: "We couldn't find that product." })).toBeVisible();
});

test("a failed load can be retried", async ({ page }) => {
  // What the proxy sends when the API is down: plain text, not JSON.
  await page.route("**/api/products?*", (route) =>
    route.fulfill({ status: 500, contentType: "text/plain", body: "Internal Server Error" }),
  );
  await page.goto("/");
  await expect(page.getByRole("main").getByRole("alert")).toContainText("Something went wrong");
  await page.unroute("**/api/products?*");
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(page.getByRole("heading", { name: "All products" })).toBeVisible();
});

test("the storefront notice shows when the shop has one", async ({ page }) => {
  await page.route("**/api/storefront", (route) =>
    route.fulfill({ json: { notice: "Free delivery this week" } }),
  );
  await page.goto("/");
  await expect(page.getByText("Free delivery this week")).toBeVisible();
});
