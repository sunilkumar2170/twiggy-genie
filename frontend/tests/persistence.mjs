// Drive only the dedicated loopback test UI. The Python test coordinator checks SQL.
import { chromium } from "playwright";
import { createInterface } from "node:readline";
import assert from "node:assert/strict";

const input = createInterface({ input: process.stdin })[Symbol.asyncIterator]();
const browser = await chromium.launch();
const page = await browser.newPage({ baseURL: "http://localhost:3100" });
const account = process.env.TWIGGY_TEST_EMAIL;

async function login() {
  await page.goto("/login");
  if (account) {
    await page.getByLabel("Email").fill(account);
    await page.getByLabel("Password").fill(process.env.TWIGGY_TEST_PASSWORD);
    await page.getByRole("button", { name: "Sign in", exact: true }).click();
    await page.getByRole("link", { name: "Profile", exact: true }).waitFor();
  } else {
    await page.getByText("Try a one-hour demo").click();
    await page.getByLabel("Delivery address").waitFor();
  }
  return (await page.request.get("/api/profile")).json();
}

async function cart() {
  const res = await page.request.get("/api/cart");
  assert.equal(res.status(), 200);
  return (await res.json()).items;
}

async function checkpoint(action, user, line) {
  console.log(
    JSON.stringify({
      action,
      user: user.id,
      line: line.id,
      dish: line.dish_id,
    }),
  );
  assert.equal((await input.next()).value, "ok");
}

try {
  const user = await login();
  assert.equal(user.provider, account ? "supabase" : "eval");
  assert.equal((await cart()).length, 0, "Requires an empty test account");
  const data = await (
    await page.request.get("/api/restaurants?is_open=true")
  ).json();
  await page.goto("/restaurants/" + data.items[0].id);
  await page.getByText("Add to cart").first().click();
  await page.getByText("Cart · 1").click();
  await page.getByText("Your cart", { exact: true }).waitFor();
  const [line] = await cart();
  await checkpoint("added", user, line);
  await page.reload();
  await page.getByText("Cart · 1").waitFor();
  assert.deepEqual(await cart(), [line]);
  await checkpoint("refreshed", user, line);
  async function restart() {
    await checkpoint("restart", user, line);
    await page.reload();
    await page.getByText("Cart · 1").waitFor();
    assert.deepEqual(await cart(), [line]);
    await checkpoint("restarted", user, line);
  }
  if (!account) await restart();
  await page.goto("/profile");
  await page.getByText("Sign out").click();
  await page.waitForURL("http://localhost:3100/");
  assert.equal((await page.request.get("/api/cart")).status(), 401);
  await checkpoint("signed-out", user, line);
  const second = await login();
  if (account) {
    assert.equal(second.id, user.id);
    assert.deepEqual(await cart(), [line]);
    await checkpoint("same-user-login", user, line);
    await restart();
  } else {
    assert.notEqual(second.id, user.id);
    assert.deepEqual(await cart(), []);
    await checkpoint("new-demo-isolated", user, line);
  }
} catch (err) {
  console.error("Browser persistence check failed", err.name);
  process.exitCode = 1;
} finally {
  await browser.close();
  process.stdin.destroy();
}
