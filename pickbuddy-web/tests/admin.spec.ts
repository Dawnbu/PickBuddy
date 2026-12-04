import { expect, test } from "@playwright/test";
test.skip(
  !process.env.PB_TEST_PASSWORD,
  "Requires the isolated browser fixture",
);
test.setTimeout(35000);
test.use({ actionTimeout: 5000 });
test("anonymous deep link, admin summaries, event drilldown and logout", async ({
  page,
  context,
}) => {
  const content: string[] = [];
  page.on("request", (req) => {
    if (req.url().includes("/content?")) content.push(req.url());
  });
  await page.goto("/admin/errors");
  await expect(page.getByRole("heading", { name: "管理员登录" })).toBeVisible();
  await page.getByLabel("账号").fill("tester");
  await page.getByLabel("密码").fill(process.env.PB_TEST_PASSWORD!);
  await page.getByRole("button", { name: "登录" }).click();
  await expect(page.getByRole("heading", { name: "错误记录" })).toBeVisible();
  await page.getByLabel("全部角色").selectOption("Review Search");
  await page.getByRole("button", { name: "查询" }).click();
  await expect(page.locator("tbody tr")).toHaveCount(2);
  await page.getByRole("link", { name: "工具暂时不可用" }).first().click();
  await expect(page.locator(".inspector")).toContainText("TOOL_UNAVAILABLE");
  await expect(page.locator(".task")).toHaveCount(3);
  expect(content.length).toBe(0);
  const playback = page.locator(".trace-replay");
  await expect(playback).toContainText("首个异常");
  await expect(page.locator(".inspector")).toContainText("连续故障");
  const step = page.getByLabel("回放事件");
  const initial = Number(await step.inputValue());
  await playback.getByText("上一步").click();
  await expect(step).toHaveValue(String(initial - 1));
  await playback.getByText("下一步").click();
  await expect(step).toHaveValue(String(initial));
  const [download] = await Promise.all([
    page.waitForEvent("download"),
    playback.getByText("复算并导出脱敏诊断包").click(),
  ]);
  expect(download.suggestedFilename()).toMatch(/^trace-.+\.json$/);
  await expect(playback).toContainText("差异 0 项");
  await playback.getByText("隔离重执行").click();
  await playback.getByText("开始重执行").click();
  await expect(playback).toContainText("原版复现一致");
  await page.getByText("查看错误详情").click();
  await expect(page.locator(".inspector pre")).toContainText("partial");
  await page.getByText("查看提问与回答").click();
  await expect(page.locator(".report-head pre")).toContainText("已隐藏");
  await expect(page.locator("body")).not.toContainText("13812345678");
  await page.getByLabel("筛选事件").selectOption("tool");
  await page
    .locator(".event-list button")
    .filter({ hasText: "工具返回" })
    .first()
    .click();
  await page.getByText("展开工具输入输出").click();
  await expect(page.locator(".inspector pre")).toContainText("69900");
  const check = async (name: string) => {
    for (const width of [1366, 390]) {
      await page.setViewportSize({ width, height: 860 });
      expect(
        await page.evaluate(
          () => document.documentElement.scrollWidth <= innerWidth,
        ),
      ).toBe(true);
      if (process.env.PB_SCREENSHOTS)
        await page.screenshot({
          path: process.env.PB_SCREENSHOTS + "/" + name + width + ".png",
          fullPage: true,
        });
    }
  };
  await check("trace");
  await page.getByText("返回记录").click();
  await expect(page.getByLabel("全部角色")).toHaveValue("Review Search");
  await page.getByRole("button", { name: "后台导航" }).click();
  await page.getByRole("link", { name: "运行概览" }).click();
  await expect(page.locator(".metrics strong").first()).toHaveText("2");
  await expect(page.locator(".health article")).toHaveCount(5);
  await expect(page.locator(".health")).toContainText("search_reviews");
  await check("overview");
  await page.getByText("部分结果").first().click();
  await expect(page.locator("tbody tr")).toHaveCount(1);
  await page.reload();
  await expect(page.locator(".pill.partial")).toHaveCount(1);
  const tab = await context.newPage();
  await tab.goto("/admin/runs");
  await expect(tab.locator("tbody tr")).toHaveCount(2);
  await page.getByText("退出登录").click();
  for (const p of [page, tab])
    await expect(p.getByText("管理员登录")).toBeVisible();
  await page.goBack();
  await expect(page.locator(".metrics")).toHaveCount(0);
  await expect(page.getByText("管理员登录")).toBeVisible();
});

test("public projection, clickable citation and reload", async ({ page }) => {
  const calls: string[] = [];
  page.on("request", (req) => {
    if (/\/api\/admin|\/trace/.test(req.url())) calls.push(req.url());
  });
  await page.request.post("/api/auth/login", {
    headers: { origin: process.env.APP_URL! },
    data: { username: "fixture", password: "fixture-local-user" },
  });
  await page.goto("/");
  await page.getByLabel("选购需求").fill("预算800");
  await page.getByRole("button", { name: "发送" }).click();
  await expect(page.locator(".answer .citation").first()).toBeVisible();
  await page.reload();
  await page.locator(".answer .citation").first().click();
  await expect(page.locator(".card[open]")).toContainText("699");
  await page.locator(".card summary").filter({hasText:"乙款标准版"}).click();
  await expect(page.locator(".card").filter({hasText:"乙款标准版"})).toContainText("室内通话");
  await expect(page.locator("article")).not.toContainText(
    /Runtime Trace|Review Search|O1|R6/,
  );
  expect(calls).toEqual([]);
});

test("site dashboard, catalog, reverse usage, session and historical decision", async ({
  page,
}) => {
  await page.goto("/admin");
  await page.getByLabel("账号").fill("tester");
  await page.getByLabel("密码").fill(process.env.PB_TEST_PASSWORD!);
  await page.getByRole("button", { name: "登录" }).click();
  await expect(page.locator(".daily div")).toHaveCount(7);
  await expect(page.locator(".biz-metrics strong").nth(3)).toHaveText("4");
  async function check(name: string) {
    for (const width of [390, 1366]) {
      await page.setViewportSize({ width, height: 870 });
      expect(
        await page.evaluate(
          () => document.documentElement.scrollWidth <= innerWidth,
        ),
      ).toBe(true);
      if (process.env.PB_SCREENSHOTS)
        await page.screenshot({
          path: process.env.PB_SCREENSHOTS + "/" + name + width + ".png",
          fullPage: true,
        });
    }
  }
  await check("dashboard");
  await page.locator("nav").getByText("账号管理").click();
  await page.getByText("fi***").waitFor();
  await page.locator(".biz tbody a").first().click();
  await expect(page.getByText("账号摘要")).toBeVisible();
  await check("accounts");
  await page.locator("nav").getByText("商品规格").click();
  await page.getByText("A · 甲款标准版").click();
  await page.getByText("2 条报价").click();
  await expect(page.getByLabel("全部规格")).toHaveValue("A");
  await page.getByText("O1 · 平台 A").click();
  await page.getByRole("button", { name: /已引用/ }).click();
  await page.getByText("决策详情").first().click();
  await expect(page.getByText("研究依据 · 当时快照")).toBeVisible();
  await expect(page.locator(".biz")).toContainText("699");
  await check("decision");
  await page.getByText("所属会话").click();
  await expect(page.getByText("账号选购会话")).toBeVisible();
  await page.getByText("Trace", { exact: true }).first().click();
  await expect(page.locator(".task")).toHaveCount(3);
  await page.getByText("返回记录").click();
  await expect(page.getByText("账号选购会话")).toBeVisible();
  await page.goto("/admin/reviews?id=R2");
  await page.reload();
  await page.locator("a.spec-link").filter({ hasText: "R1" }).first().click();
  await expect(page.locator(".biz blockquote")).toContainText("人声");
  await page.locator("nav").getByText("数据来源").click();
  await page.getByText("听感笔记").click();
  await expect(page.getByLabel("全部来源")).toHaveValue("听感笔记");
  await page.getByLabel("关键词").fill("xxx不存在");
  await page.getByRole("button", { name: "查询" }).click();
  await expect(page.getByText("暂无匹配记录")).toBeVisible();
  await page.locator("nav").getByText("系统信息").click();
  await expect(page.locator(".biz")).toContainText("scripted");
  await expect(page.locator(".biz")).toContainText("search_products");
});
