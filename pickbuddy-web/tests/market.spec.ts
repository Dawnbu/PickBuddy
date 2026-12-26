import { test, expect, Page } from "@playwright/test";
import { randomUUID } from "node:crypto";

test.beforeEach(async ({ page, baseURL }) => {
  await page.route("**/*", (route) => {
    if (
      !route
        .request()
        .url()
        .startsWith(baseURL + "/")
    )
      throw Error("unexpected destination");
    return route.continue();
  });
  page.on("pageerror", (error) => {
    throw error;
  });
});
async function chooseModel(page: Page, dialogsHandled = false) {
  const ref = process.env.PB_TEST_MODEL;
  if (!ref)
    throw new Error(
      "需要通过 PB_TEST_MODEL 明确指定测试模型，系统 API 可能收费",
    );
  const list = page.getByLabel("选购模型");
  await expect(list).toBeVisible();
  if ((await list.inputValue()) !== ref) {
    if (!dialogsHandled) page.once("dialog", (d) => d.accept());
    await list.selectOption(ref);
  }
}

async function login(page: Page, account: string) {
  await page.goto("/#login");
  await page.locator("input[name=username]").fill(process.env[account]!);
  await page.locator("input[name=password]").fill(process.env[account + "_PASSWORD"]!);
  await page.getByRole("button", { name: "登录", exact: true }).click();
  await expect(page.locator(".avatar")).toBeVisible();
}
test("站内内容、手机与桌面布局", async ({ page }) => {
  await page.goto("/");
  await expect(page.locator(".card")).toHaveCount(24);
  for (const width of [1366, 390]) {
    await page.setViewportSize({ width, height: 850 });
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth),
    ).toBeLessThanOrEqual(width);
  }
  await page.getByRole("button", { name: "相机", exact: true }).click();
  await expect(page.locator(".card").first()).toContainText("EOS R50");
  await page.goto("/#community");
  await page.locator(".story").first().click();
  await expect(page.locator("article .prose")).toBeVisible();
});
test("注册、领券、加购、结算与模拟付款", async ({ page }) => {
  await page.goto("/#login");
  await page.getByText("注册账号").click();
  page.on("dialog", (d) => d.accept());
  await page
    .locator("input[name=username]")
    .fill("e2e" + randomUUID().slice(0, 9));
  await page.locator("input[name=password]").fill(randomUUID());
  await page.locator("input[name=nickname]").fill("浏览器回归");
  await page.getByText("注册并登录").click();
  await expect(page.locator(".avatar")).toBeVisible();
  await page.goto("/#offers");
  await page.locator("input[name=detail]").fill("体验地址");
  await page.getByText("新增地址").click();
  await expect(page.locator("select")).toHaveValue(/\d+/);
  await page
    .locator(".deal")
    .filter({ hasText: "全场满 600" })
    .getByText("领取优惠券")
    .click();
  await expect(page.getByText("可使用")).toBeVisible();
  await page.goto("/#item/1");
  await page.getByText("加入购物车", { exact: true }).click();
  await page
    .locator("select")
    .last()
    .selectOption({ label: "全场满 600 减 120" });
  await page.getByText("核算本店到手价").click();
  await expect(page.locator(".checkout")).toContainText("应付 ¥589");
  await page.getByText("提交订单").click();
  await page.getByRole("button", { name: "模拟支付" }).click();
  await expect(page.locator("main")).toContainText("已支付");
  await page.getByText("申请整单退款").click({ trial: true });
});
test("选购对话、证据和商品返回", async ({ page }) => {
  await login(page, "PB_TEST_CUSTOMER");
  await page.locator(".ask input").fill("通勤降噪耳机 800 元以内");
  await page.locator(".ask button").click();
  await chooseModel(page);
  await expect(page.locator(".answer .card").first()).toBeVisible({
    timeout: 185000,
  });
  await expect(page.getByText(/模型调用 \d+ 次/)).toBeVisible();
  await expect(page.locator('.answer a[href^="#post/"]').first()).toBeVisible();
  await page.locator(".answer .card a").first().click();
  await expect(page.locator(".detail")).toContainText("问助手");
});
test("运营与商家权限", async ({ page }) => {
  await login(page, "PB_TEST_ADMIN");
  await page.goto("/#admin");
  await expect(page.locator("main")).toContainText("connected");
  await page.getByText("知识审核").click();
  await expect(page.getByText("阅读原文").first()).toBeVisible();
  await page.context().clearCookies();
  await page.goto("/#login");
  await page.reload();
  await login(page, "PB_TEST_STORE");
  await page.goto("/#merchant/listings");
  await expect(page.locator("main")).toContainText("WH-CH720N");
});

test("综合商城按题材、规格和生活别名选购", async ({ page }) => {
  await page.goto("/");
  const cards = page.locator(".card");
  const select = (name: string) =>
    page.getByRole("button", { name, exact: true }).click();
  await expect(cards).toHaveCount(24);
  for (const title of ["短袖T恤", "冬被", "卷纸"])
    await expect(cards.filter({ hasText: title }).first()).toBeVisible();
  await select("图书");
  await expect(page.locator(".subtopics button")).toHaveCount(14);
  await expect
    .poll(() =>
      cards
        .locator(".kind")
        .allTextContents()
        .then((xs) => new Set(xs).size),
    )
    .toBe(13);
  await select("科幻小说");
  await expect(cards).toHaveCount(5);
  await expect(cards.filter({ hasText: "科幻小说" })).toHaveCount(5);
  await page.setViewportSize({ width: 390, height: 850 });
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth),
  ).toBeLessThanOrEqual(390);
  await select("推理悬疑");
  await expect(cards.first()).toContainText("嫌疑人X的献身");
  await select("服饰");
  await select("短袖T恤");
  await expect(cards.first()).toContainText("纯棉圆领");
  await cards.first().locator("a").first().click();
  await page
    .locator(".scroll .line")
    .filter({ hasText: "白色·XL" })
    .first()
    .click();
  await expect(page.locator(".detail")).toContainText("白色·XL");
  await page.goto("/#home?q=" + encodeURIComponent("厕纸 140g"));
  await expect(cards).toHaveCount(1);
  await expect(cards.first()).toContainText("维达");
  await page.goto("/#home?q=" + encodeURIComponent("被子 200x230"));
  await expect(cards).toHaveCount(6);
  await expect(cards.filter({ hasText: "200×230" })).toHaveCount(6);
});

test("个人中心管理记忆、移动布局和跨会话推荐", async ({ page }) => {
  await page.goto("/#login");
  await page.getByText("注册账号").click();
  page.on("dialog", (d) => d.accept());
  await page
    .locator("input[name=username]")
    .fill("e2e" + randomUUID().slice(0, 9));
  await page.locator("input[name=password]").fill(randomUUID());
  await page.locator("input[name=nickname]").fill("记忆回归");
  await page.locator("input[name=consent]").check();
  await page.getByText("注册并登录").click();
  await expect(page.locator(".avatar")).toBeVisible();
  await page.goto("/#me/memory");
  const automatic = page.getByLabel("从日常对话中自动整理长期偏好和使用经历");
  await expect(automatic).not.toBeChecked();
  await automatic.click();
  await expect(automatic).toBeChecked();
  await page.getByText("添加记忆", { exact: true }).click();
  await page.locator(".memory-form input[name=body]").fill("我喜欢推理小说");
  await page.getByText("保存记忆", { exact: true }).click();
  const row = page.locator("article").filter({ hasText: "小说" });
  await row.getByText("编辑", { exact: true }).click();
  await row.locator("input[name=body]").fill("我喜欢科幻小说");
  await row.getByText("保存修改").click();
  await expect(row).toContainText("我喜欢科幻小说");
  await row.getByText("停用", { exact: true }).click();
  await row.getByText("启用", { exact: true }).click();
  await expect(row).toContainText("生效中");
  for (const width of [1366, 390]) {
    await page.setViewportSize({ width, height: 850 });
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth),
    ).toBeLessThanOrEqual(width);
  }
  await page.goto("/#ask");
  await chooseModel(page, true);
  await page
    .locator("input[name=text]")
    .fill("推荐一本图书，结合我的偏好直接推荐");
  await page.locator("input[name=text]").press("Enter");
  await page.locator('.answer a[href="#me/memory"]').click({ timeout: 185000 });
  await row.getByText("删除", { exact: true }).click();
  await expect(row).toHaveCount(0);
});

test("模型设置、评测中心与角色配置走 Java 入口", async ({ page }) => {
  await login(page, "PB_TEST_ADMIN");
  await page.goto("/#admin/research");
  await expect(page.locator("main")).toContainText("次研究");
  await page.getByLabel("研究状态").selectOption("Empty");
  await page.getByRole("button", { name: "查询会话" }).click();
  await expect(page.locator("main")).toContainText("0 次研究");
  await page.goto("/#admin/config");
  await expect(page.locator(".agent-page")).toContainText("系统初始配置");
  await page.goto("/#admin/lab");
  await expect(page.locator(".agent-tabs").first()).toContainText("RAG 评测");
  await page.getByRole("link", { name: "Agent 端到端" }).click();
  await expect(page.locator("main")).toContainText("基线");
  await page.getByRole("link", { name: "失败案例", exact: true }).click();
  await expect(page.locator("main")).toContainText("回归");
  await page.context().clearCookies();
  await login(page, "PB_TEST_CUSTOMER");
  await page.goto("/#me/models");
  await expect(
    page.getByLabel("选购模型").locator("option").nth(1),
  ).toBeAttached();
  const name = "回归配置-" + randomUUID().slice(0, 6);
  await page.locator("input[name=name]").fill(name);
  await page.locator("input[name=base]").fill("https://example.invalid/v1");
  await page.locator("input[name=model]").fill("test-model");
  const key = randomUUID();
  await page.locator("input[name=key]").fill(key);
  await page.getByRole("button", { name: "保存", exact: true }).click();
  const card = page
    .locator("section")
    .filter({ hasText: name })
    .filter({ hasText: "测试连接" });
  await expect(card).toBeVisible();
  await expect(page.locator("body")).not.toContainText(key);
  page.once("dialog", (d) => d.accept());
  await card.getByRole("button", { name: "删除" }).click();
  await expect(card).toHaveCount(0);
});

test("管理员 Trace 概览、逐次用量、回放及错误定位", async ({ page }) => {
  await login(page, "PB_TEST_ADMIN");
  await page.goto("/#admin/runtime");
  await expect(page.getByText("工具健康", { exact: true })).toBeVisible();
  await expect(page.locator(".health-grid")).toContainText("商品检索");
  const first = page.locator('.trace-view a[href*="runs?rid="]').first();
  if (!(await first.count())) {
    await expect(page.getByText("当前范围没有记录")).toBeVisible();
    return;
  }
  await first.click();
  await expect(page.getByText("任务时间线", { exact: true })).toBeVisible();
  await expect(page.getByText("逐次用量与计费", { exact: true })).toBeVisible();
  const usage = page
    .locator(".trace-view section")
    .filter({ hasText: "逐次用量与计费" });
  if (await usage.locator("summary").count()) {
    await usage.locator("summary").first().click();
    await expect(usage).toContainText("用量来源");
    const jump = usage.getByText(/定位返回/).first();
    if (await jump.count()) {
      await jump.click();
      await expect(page.locator(".trace-focus")).toContainText("operation_id");
    }
  }
  for (const width of [1366, 390]) {
    await page.setViewportSize({ width, height: 880 });
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth),
    ).toBeLessThanOrEqual(width);
  }
  await page.getByLabel("回放事件").fill("1");
  await page.getByRole("button", { name: "下一步", exact: true }).click();
  await expect(page.locator("#step-2")).toHaveAttribute("aria-pressed", "true");
  const replay = page.getByRole("button", { name: "复算工具治理" });
  if (await replay.isEnabled()) {
    await replay.click();
    await expect(page.locator(".trace-view")).toContainText("次治理核对");
    const download = page.waitForEvent("download");
    await page.getByRole("button", { name: "导出脱敏轨迹" }).click();
    expect((await download).suggestedFilename()).toMatch(/^trace-.*\.json$/);
  }
  await page.goto("/#admin/errors");
  await expect(page.locator(".trace-view")).toContainText("异常调用与恢复");
  const fault = page.locator(".trace-view p.fault a").first();
  if (await fault.count()) {
    const target = new URLSearchParams(
      (await fault.getAttribute("href"))!.split("?")[1],
    ).get("seq");
    await fault.click();
    await expect(page.locator("#step-" + target)).toHaveAttribute(
      "aria-pressed",
      "true",
    );
  }
});
