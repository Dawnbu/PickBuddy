import { expect, test } from "@playwright/test";

test("默认联网选购使用普通输入框，支持停止并保留 Run", async ({ page }) => {
  test.skip(process.env.PB_TEST_ONLINE !== "1");
  await page.goto("/");
  await expect(page.getByText("临时联网")).toHaveCount(0);
  await page.getByRole("button", {name:"登录",exact:true}).first().click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("用户名").fill("fixture");
  await dialog.getByLabel("密码").fill("fixture-local-user");
  await dialog.getByRole("button", { name: "登录", exact: true }).click();
  await expect(dialog).toHaveCount(0);
  const input = page.getByLabel("选购需求");
  await input.fill("京东 SKU 1000000001 当前价格");
  await page.getByLabel("允许搜索兜底").uncheck();
  await page.getByRole("button", { name: "发送",exact:true }).click();
  await expect(page.locator(".live-source")).toContainText("1299.00");
  await page.getByText("本轮执行过程").click();
  await expect(page.getByText(/Product Search · 查询完成/)).toBeVisible();
  await page.locator(".run-usage summary").click();
  await expect(page.locator(".run-usage")).toContainText("工具 1 / 8 次");
  await expect(page.locator(".run-usage")).toContainText("未核算");
  await expect(page.locator(".run-usage")).toContainText("整轮合计");
  await expect(page.locator(".live-source a")).toHaveAttribute("href", "https://item.jd.com/1000000001.html");
  await expect(page).toHaveURL(/\/chat\//);
  await expect(page.getByText(/未查到可核实的在售标价/)).toHaveCount(0);
  await input.fill("京东 SKU 1000000003 当前价格");
  await page.getByRole("button", { name: "发送",exact:true }).click();
  await expect(page.getByText(/未查到可核实的在售标价/)).toBeVisible();
  await input.fill("京东 SKU 1000000002 当前价格");
  await page.getByRole("button", { name: "发送",exact:true }).click();
  await page.getByRole("button", { name: "停止",exact:true }).click();
  await expect(page.getByText("已停止研究").first()).toBeVisible();
});

test("个人中心分开显示登录和读取状态，支持断开", async ({ page }) => {
  test.skip(process.env.PB_TEST_ONLINE !== "1");
  await page.goto("/");
  await page.getByRole("button", {name:"登录",exact:true}).first().click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("用户名").fill("fixture");
  await dialog.getByLabel("密码").fill("fixture-local-user");
  await dialog.getByRole("button", { name: "登录", exact: true }).click();
  await expect(dialog).toHaveCount(0);
  await page.getByRole("button", { name: "个人中心", exact: true }).click();
  await expect(page.getByRole("heading", { name: /JustOneAPI.*已配置/ })).toBeVisible();
  await expect(page.getByText("browser-test-only")).toHaveCount(0);
  for (const name of ["京东浏览器","小红书 MCP"]) {
    const panel = page.locator("h4").filter({hasText:name}).locator("..");
    await panel.getByRole("button",{name:"连接",exact:true}).click();
    await expect(panel).toContainText("等待扫码确认");
    if (name === "小红书 MCP") await expect(panel.getByRole("img")).toHaveCount(1);
    await panel.getByText("检查登录").click();
    await expect(panel).toContainText("已登录");
    await expect(panel).toContainText("尚未读取");
    await expect(panel.getByRole("img")).toHaveCount(0);
    await panel.getByText("断开连接").click();
    await expect(panel).toContainText("未连接");
  }
});

test("普通对话展示京东搜索价与结算提示", async ({ page }) => {
  test.skip(process.env.PB_TEST_ONLINE !== "1");
  await page.goto("/");
  await page.getByRole("button", { name: "登录", exact: true }).first().click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("用户名").fill("fixture");
  await dialog.getByLabel("密码").fill("fixture-local-user");
  await dialog.getByRole("button", { name: "登录", exact: true }).click();
  await expect(dialog).toHaveCount(0);
  await page.getByLabel("选购需求").fill("只查京东手机报价");
  await page.getByLabel("允许搜索兜底").uncheck();
  await page.getByRole("button", { name: "发送", exact: true }).click();
  const quote = page.locator(".live-source").filter({ hasText: "JustOneAPI" });
  await expect(quote).toContainText("¥1099.00");
  await expect(quote).toContainText("京东搜索价");
  await expect(quote).toContainText("实际价格以京东结算页为准");
  await expect(quote).toContainText("测试旗舰店 · SKU 1000000004");
  await expect(quote.locator("a")).toHaveAttribute("href", "https://item.jd.com/1000000004.html");
  await expect(page.getByText("browser-test-only")).toHaveCount(0);
});
