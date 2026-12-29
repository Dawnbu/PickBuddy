import { expect, test } from "@playwright/test";
import { randomUUID } from "node:crypto";

const isolated = process.env.PB_CI_SMOKE === "1" && process.env.APP_URL === "https://127.0.0.1:19443";
test.use({ ignoreHTTPSErrors: isolated });

test("社区热榜跳转、模拟订单和额度到账", async ({ page, baseURL }) => {
  test.skip(!isolated && baseURL !== "http://127.0.0.1:8027", "仅供本地模拟环境");
  const api = page.request;
  const headers = { "X-PB-Request": "1" };
  const mode = await (await api.get("/api/shopping-mode")).json();
  expect(mode.source_mode).toBe("discovery");
  const signup = await api.post("/api/auth/register", {
    headers,
    data: { username: "smoke-" + randomUUID(), password: randomUUID(), nickname: "本地回归", consent: true },
  });
  expect(signup.ok()).toBeTruthy();
  expect((await api.get("/api/ai/config")).status()).toBe(403);
  expect((await api.get("/internal/runs/test/context")).status()).toBe(404);
  expect((await api.get("/api/credits")).headers()["cache-control"]).toContain("no-store");
  const item = {
    id: 19,
    channel: "京东",
    title: "测试耳机",
    price: 8800,
    people: 7,
    sku: "123456789",
    url: "https://item.jd.com/123456789.html",
    observed_ms: Date.now(),
  };
  await page.route("**/api/community/hot", (route) => route.fulfill({ json: [item] }));
  await page.route("**/api/community/hot/19", (route) => route.fulfill({ json: item }));
  await page.goto("/#community");
  await page.getByText(item.title).click();
  await expect(page.getByText("前往京东")).toHaveAttribute("href", item.url);
  await page.getByText("让 AI 帮我分析").click();
  await expect(page.locator("input[name=text]")).toHaveValue(new RegExp(item.sku));
  await page.getByText("决策额度与订单").click();
  await expect(page.getByText("可用 3 次", { exact: true })).toBeVisible();
  await page.getByText("创建订单", { exact: true }).first().click();
  await page.getByRole("button", { name: "模拟支付", exact: true }).click();
  await expect(page.getByText("可用 23 次", { exact: true })).toBeVisible({ timeout: 15000 });
  const detail = await (await api.get("/api/credits")).json();
  expect(detail.orders).toHaveLength(1);
  expect(detail.orders[0].state).toBe("FULFILLED");
  expect(detail.orders[0]).not.toHaveProperty("req");
  expect(detail.orders[0]).not.toHaveProperty("uid");
  await api.post("/api/credits/orders/" + detail.orders[0].id + "/simulate-payment", { headers, data: {} });
  expect((await (await api.get("/api/credits")).json()).available).toBe(23);
});
