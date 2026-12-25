import { test, expect, type Page } from "@playwright/test";

async function demo(page: Page) {
  await page.goto("/login");
  await page.getByText("Try a one-hour demo").click();
  await expect(page.getByLabel("Delivery address")).toBeVisible();
  await page.goto("/genie");
  await expect(page.getByLabel("Draft message")).toBeVisible();
}
async function ask(page: Page, text: string) {
  const n = await page.locator(".assistant").count();
  await page.getByLabel("Draft message").fill(text);
  await page.getByRole("button", { name: "Ask Genie" }).click();
  await expect(page.locator(".assistant")).toHaveCount(n + 1, {
    timeout: 60000,
  });
}

test("real streamed menu, stored thread, quantity, approval and cancellation", async ({
  page,
}) => {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await demo(page);
  await ask(page, "Find a dosa");
  await expect(page.locator(".pick button").first()).toBeVisible();
  if (process.env.TWIGGY_VERIFY)
    await page.screenshot({ path: "../.local/desktop-chat.png" });
  await expect(page.locator(".pick").first()).toContainText(/Dosa/);
  await page.locator(".pick button").first().click();
  await expect(page.locator(".basket-line")).toHaveCount(1);
  await ask(page, "Make it two");
  await expect(page.locator(".stepper strong")).toHaveText("2");
  await page.reload();
  await expect(page.locator(".assistant")).toHaveCount(3);
  await ask(page, "place my order");
  await expect(page.locator(".slip")).toContainText("Total");
  expect(await (await page.request.get("/api/orders")).json()).toEqual([]);
  await page.getByRole("button", { name: "Confirm this order" }).click();
  await expect(page.locator(".track")).toBeVisible();
  await ask(page, "Where is my order?");
  await ask(page, "Cancel it");
  await expect(page.locator(".assistant").last()).toContainText("cancelled");
  await page.getByRole("button", { name: "New conversation" }).click();
  await expect(page.locator(".assistant")).toHaveCount(0);
  await page
    .locator(".threads button")
    .filter({ hasText: "Find a dosa" })
    .click();
  await expect(page.locator(".assistant").last()).toContainText("cancelled");
  expect(errors).toEqual([]);
});

test("mobile chat, editable speech, permission denial, basket and history", async ({
  page,
}) => {
  await page.setViewportSize({ width: 375, height: 812 });
  await page.addInitScript(() => {
    let calls = 0;
    Object.defineProperty(window, "SpeechRecognition", {
      value: class {
        onresult!: (x: unknown) => void;
        onerror!: (x: unknown) => void;
        onend!: () => void;
        start() {
          if (!calls++) this.onresult({ results: [[{ transcript: "Yes" }]] });
          else this.onerror({ error: "not-allowed" });
          this.onend();
        }
        abort() {}
        stop() {}
      },
    });
  });
  await demo(page);
  await page.getByRole("button", { name: "Speak" }).click();
  await expect(page.getByLabel("Draft message")).toHaveValue("Yes");
  await page.getByRole("button", { name: "Ask Genie" }).click();
  await expect(page.locator(".dialog").getByRole("alert")).toContainText(
    "confirmation button",
  );
  await page.getByRole("button", { name: "Speak" }).click();
  await expect(page.getByRole("status")).toContainText("denied");
  await ask(page, "Mujhe ₹250 ke andar spicy veg khana chahiye");
  await expect(page.locator(".pick").first()).toBeVisible();
  await expect(page.locator(".pick button").first()).toBeVisible();
  if (process.env.TWIGGY_VERIFY)
    await page.screenshot({ path: "../.local/mobile-chat.png" });
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth),
  ).toBeLessThanOrEqual(375);
  await page.getByRole("button", { name: /Basket ·/ }).click();
  await expect(page.getByText("Your basket", { exact: true })).toBeVisible();
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: "Chats", exact: true }).click();
  await expect(page.getByText("New conversation")).toBeVisible();
});

test("group invitation, live participant total and host handoff", async ({
  page,
  browser,
}) => {
  await demo(page);
  await page.getByText("Group order", { exact: true }).click();
  await page.getByText("Start a group").click();
  const url = await page.getByLabel("Copy invitation link").inputValue();
  const visitor = await browser.newPage({ baseURL: new URL(url).origin });
  try {
    await demo(visitor);
    await visitor.goto(url);
    await visitor.reload();
    await visitor.getByText("Join shared basket").click();
    await visitor.getByLabel("Group restaurant").selectOption("R001");
    await visitor.getByLabel("Group dish").selectOption("D0001");
    await expect(visitor.getByText(/Guest 1 .*343/)).toBeVisible();
    await expect(visitor.getByText("Move to checkout")).toHaveCount(0);
    await expect(page.getByText(/Guest 1 .*343/)).toBeVisible({
      timeout: 16000,
    });
    await page.getByText("Move to checkout").click();
    await expect(page.locator(".basket-line")).toContainText("Masala Dosa");
    expect(await (await page.request.get("/api/orders")).json()).toEqual([]);
  } finally {
    await visitor.close();
  }
});
