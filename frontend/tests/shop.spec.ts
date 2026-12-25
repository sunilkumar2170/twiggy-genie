import { expect, test } from "@playwright/test";
test("registration demo, search, persistent basket, history, logout and ownership", async ({
  page,
}) => {
  const issues: string[] = [];
  page.on("pageerror", (e) => issues.push(e.name));
  page.on("console", (m) => {
    if (m.type() === "error") issues.push(m.type());
  });
  page.on("response", (r) => {
    if (r.status() >= 400) issues.push(new URL(r.url()).pathname);
  });
  await page.goto("/");
  await expect(page.locator("a.card h3").first()).toBeVisible();
  await page.getByLabel("City", { exact: true }).selectOption("Bengaluru");
  await page.getByRole("link", { name: "Sign in" }).click();
  await page.getByText("Create an account", { exact: false }).click();
  await page.getByText("Try a one-hour demo").click();
  await page.getByLabel("Delivery address").fill("Sample address");
  await page.getByLabel("Allergens, comma separated").fill("peanut");
  await page.getByText("Save preferences").click();
  await page.getByLabel("Search dishes").fill("vegetarian food");
  await page.getByRole("button", { name: "Search", exact: true }).click();
  await expect(page.getByText("Matching dishes")).toBeVisible();
  await page.locator("article.card a").first().click();
  await page.getByRole("button", { name: "Add to cart" }).first().click();
  await page.getByText("Cart · 1").click();
  await page.getByLabel("Increase").click();
  await expect(page.getByText("Cart · 2")).toBeVisible();
  await page.reload();
  await expect(page.getByText("Cart · 2")).toBeVisible();
  await page.getByLabel("Decrease").click();
  await expect(page.getByText("Cart · 1")).toBeVisible();
  await page.getByText("Checkout").click();
  await page.getByText("Generate secure preview").click();
  await expect(page.getByText(/Sample address/)).toBeVisible();
  await page.getByText("Confirm & place order", { exact: false }).click();
  await expect(page.getByText("PLACED", { exact: true })).toBeVisible();
  const path = new URL(page.url()).pathname;
  await expect(page.getByText("ACCEPTED", { exact: true })).toBeVisible({
    timeout: 25000,
  });
  await page.getByRole("link", { name: "Orders", exact: true }).click();
  await expect(page.locator('a[href="' + path + '"]')).toBeVisible();
  await page.getByRole("link", { name: "Genie", exact: true }).click();
  await page.getByLabel("Draft message").fill("dosa");
  await expect(page.getByText("Ask Genie")).toBeEnabled();
  await page.getByRole("link", { name: "Profile", exact: true }).click();
  await page.getByText("Sign out").click();
  await expect(page.getByRole("link", { name: "Sign in" })).toBeVisible();
  expect((await page.request.get("/api/profile")).status()).toBe(401);
  await page.goto("/login");
  await page.getByText("Try a one-hour demo").click();
  await expect(page.getByLabel("Delivery address")).toBeVisible();
  expect((await page.request.get("/api" + path)).status()).toBe(404);
  expect(await (await page.request.get("/api/orders")).json()).toEqual([]);
  expect(issues).toEqual([]);
});
test("isolated demo checkout and tracking", async ({ page }) => {
  await page.goto("/login");
  await page.getByText("Try a one-hour demo").click();
  await page.getByLabel("Delivery address").fill("Demo address");
  await page.getByText("Save preferences").click();
  await expect(page.getByText("Restaurants near you")).toBeVisible();
  await page.goto("/restaurants/R001");
  await page.getByText("Add to cart").first().click();
  await page.getByText("Cart · 1").click();
  await page.getByText("Checkout").click();
  await page.getByText("Generate secure preview").click();
  await page.getByText("Confirm & place order", { exact: false }).click();
  await expect(page.getByText("Track order")).toBeVisible();
  await expect(page.getByText("PLACED", { exact: true })).toBeVisible();
});
test("mobile discovery fits the screen", async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 800 });
  await page.goto("/");
  await expect(page.getByText("Restaurants near you")).toBeVisible();
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth),
  ).toBeLessThanOrEqual(375);
});
