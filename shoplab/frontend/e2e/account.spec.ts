import { expect, test } from "@playwright/test";

import { newEmail, PASSWORD, signUp } from "./helpers";

test("sign up, stay signed in after a reload, sign out, sign in", async ({ page }) => {
  const email = newEmail();
  const account = page.getByRole("navigation", { name: "Account" });

  await page.goto("/");
  await account.getByRole("link", { name: "Sign up" }).click();
  await page.getByLabel("Name").fill("Meera Iyer");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel(/^Password/).fill(PASSWORD);
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(account).toContainText("Meera Iyer");
  await expect(page).toHaveURL("/");

  await page.reload();
  await expect(account).toContainText("Meera Iyer");

  await account.getByRole("button", { name: "Sign out" }).click();
  await account.getByRole("link", { name: "Sign in" }).click();
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("main").getByRole("button", { name: "Sign in" }).click();
  await expect(account).toContainText("Meera Iyer");
});

test("an email that is already used is refused", async ({ page }) => {
  await page.goto("/sign-up");
  await page.getByLabel("Name").fill("Asha Rao");
  await page.getByLabel("Email").fill("asha@shoplab.test");
  await page.getByLabel(/^Password/).fill(PASSWORD);
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page.getByRole("main").getByRole("alert")).toHaveText(
    "An account with this email already exists.",
  );
});

test("a wrong password is refused", async ({ page }) => {
  const email = await signUp(page);
  await page.context().clearCookies();
  await page.goto("/sign-in");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill("not-the-password");
  await page.getByRole("main").getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("main").getByRole("alert")).toHaveText("Wrong email or password.");
});
