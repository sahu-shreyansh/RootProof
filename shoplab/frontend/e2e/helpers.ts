import { expect, type Page } from "@playwright/test";

export const PASSWORD = "shoplab-demo";

/** A new address each time, so tests can run together and again on the same database. */
export function newEmail(): string {
  return `e2e-${crypto.randomUUID()}@shoplab.test`;
}

/** Create an account through the API. The page is then signed in. */
export async function signUp(page: Page, name = "Meera Iyer"): Promise<string> {
  const email = newEmail();
  const response = await page.request.post("/api/users", {
    data: { email, name, password: PASSWORD },
  });
  expect(response.status()).toBe(201);
  return email;
}

export async function putInCart(page: Page, productId: string, quantity: number) {
  const response = await page.request.put(`/api/cart/items/${productId}`, { data: { quantity } });
  expect(response.status()).toBe(200);
}

export async function fillAddress(page: Page) {
  await page.getByLabel("Full name").fill("Meera Iyer");
  await page.getByLabel("Address").fill("12 Lake Road, Pune");
}
