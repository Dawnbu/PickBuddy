import { expect, test, type Page } from "@playwright/test";
import { randomUUID } from "node:crypto";

test.beforeEach(async ({ baseURL, page }) => {
  test.skip(baseURL !== "http://127.0.0.1:8027", "仅用于本机联网选购环境");
  expect((await (await page.request.get("/api/shopping-mode")).json()).source_mode).toBe("discovery");
});

async function register(page: Page, consent = true) {
  const username = "ui-" + randomUUID();
  const password = randomUUID();
  await page.getByText("注册账号", { exact: true }).click();
  await page.locator("input[name=username]").fill(username);
  await page.locator("input[name=password]").fill(password);
  await page.locator("input[name=nickname]").fill("选购体验测试");
  if (consent) await page.locator("input[name=consent]").check();
  page.once("dialog", dialog => dialog.accept());
  await page.getByText("注册并登录", { exact: true }).click();
  await expect(page.locator(".avatar")).toBeVisible();
  return { username, password };
}

test("真实选购：提交一次需求并核对商品卡与额度", async ({ page }) => {
  test.skip(!process.env.PB_LIVE_QUESTION, "显式指定问题才会调用可能收费的第三方服务");
  test.setTimeout(330000);
  const question = process.env.PB_LIVE_QUESTION!;
  await page.goto("/");
  await page.getByLabel("选购需求").fill(question);
  await page.getByText("登录后继续").click();
  await register(page);
  const model = page.getByLabel("选购模型");
  await expect(model.locator('option[value="system"]')).toHaveCount(1);
  page.once("dialog", dialog => dialog.accept());
  await model.selectOption("system");
  const input = page.locator("input[name=text]");
  await expect(input).toHaveValue(question);
  await page.getByRole("button", { name: "发送", exact: true }).click();
  await expect(page.locator(".bubble")).toHaveText(question, { timeout: 15000 });
  const path = "/sessions/" + new URL(page.url()).hash.split("/")[1] + "/messages";
  await expect.poll(async () => (await (await page.request.get(path)).json()).at(-1).state,
    { timeout: 290000, intervals: [2500, 4000] }).not.toMatch(/^(Pending|Running)$/);
  const run = (await (await page.request.get(path)).json()).at(-1);
  console.log(run.id, run.state, run.answer?.text, run.answer?.products?.map((p: { sku: string; price: number }) => [p.sku, p.price]));
  await expect(page.locator(".answer .prose").first()).toBeVisible({ timeout: 10000 });
  await page.setViewportSize({ width: 1280, height: 1700 });
  await page.screenshot({ path: test.info().outputPath("answer.png"), fullPage: true });
  if (run.state === "Failed") {
    await expect(page.getByText("可用 3 次", { exact: false })).toBeVisible();
  }
  expect(run.state).toBe("Completed");
  const cards = page.locator(".external-offer");
  expect(run.answer.products.length).toBeGreaterThan(0);
  await expect(page.locator(".advice")).not.toContainText(/参考价|未经核实|\bp\d+\b|连续无效动作/i);
  const firstPrice = run.answer.products[0].price / 100;
  expect(run.answer.text.replaceAll(",", "")).toContain(String(firstPrice));
  await expect(cards).toHaveCount(run.answer.products.length);
  const extraCount = run.answer.products.length - 1;
  await expect(page.locator(".alternatives .external-offer")).toHaveCount(extraCount);
  await expect(page.getByRole("heading", { name: "其他可选商品" })).toHaveCount(extraCount ? 1 : 0);
  for (const [i, item] of run.answer.products.entries()) {
    expect(item.url).toMatch(/^https:\/\//);
    await expect(cards.nth(i).locator("a")).toHaveAttribute("href", item.url);
    await expect(cards.nth(i)).toContainText(item.channel);
    await expect(cards.nth(i)).not.toContainText(item.channel + "价");
    expect(run.answer.text).not.toContain(item.channel + "价");
    await expect(cards.nth(i).locator("strong")).toHaveText("¥" + (item.price / 100).toLocaleString("zh-CN"));
    if (i > 0) {
      const diff = item.price - run.answer.products[0].price;
      const label = diff === 0 ? "与首选同价" : (diff < 0 ? "比首选便宜 ¥" : "比首选贵 ¥") + (Math.abs(diff) / 100).toLocaleString("zh-CN");
      await expect(cards.nth(i).locator(".price-difference")).toHaveText(label);
    }
  }
  await expect(page.getByText("可用 2 次", { exact: false })).toBeVisible();
  await page.setViewportSize({ width: 375, height: 812 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(375);
  await page.getByText("保存方案", { exact: true }).click();
  await expect(page.getByRole("status")).toHaveText("已保存");
  await page.reload();
  await expect(page.locator(".external-offer")).toHaveCount(run.answer.products.length);
  await page.goto("/#me/personal");
  await page.getByText("查看当时的建议与报价").first().click();
  await expect(page.locator(".external-offer")).toHaveCount(run.answer.products.length);
});

test("游客首页、导航、后退和窄屏菜单", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", error => errors.push(error.message));
  page.on("response", r => {
    if (r.status() >= 400 || /\/(sessions|api\/credits|api\/ai\/profiles)/.test(r.url())) errors.push(r.url());
  });
  await page.goto("/");
  await expect(page.locator("main h2").first()).toHaveText("选购助手");
  await expect(page.locator("nav .active")).toHaveText("选购助手");
  await page.getByRole("link", { name: "社区" }).click();
  await expect(page.getByPlaceholder("搜索笔记")).toBeVisible();
  await page.locator(".logo").click();
  await expect(page.getByLabel("选购需求")).toBeVisible();
  await page.reload();
  await expect(page.locator("nav .active")).toHaveText("选购助手");
  await page.goBack();
  await expect(page.locator("nav .active")).toHaveText("社区");
  for (const width of [320, 390, 768]) {
    await page.setViewportSize({ width, height: 812 });
    if (await page.getByLabel("菜单").isVisible()) await page.getByLabel("菜单").click();
    await page.getByRole("link", { name: "选购助手" }).click();
    await expect(page.getByLabel("选购需求")).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    await page.goto("/#community");
  }
  expect(errors).toEqual([]);
});

test("登录后保留问题，未授权不自动发送，退出后不展示会话", async ({ page }) => {
  const sent: string[] = [];
  page.on("request", r => {
    if (r.method() === "POST" && r.url().includes("/sessions")) sent.push(r.url());
  });
  await page.goto("/");
  await page.getByLabel("选购需求").fill("想比较 A & B 的价格 #优惠");
  await page.getByText("登录后继续").click();
  const credentials = await register(page, false);
  await page.getByText("开启选购研究").click();
  await expect(page.locator("input[name=text]")).toHaveValue("想比较 A & B 的价格 #优惠");
  await expect(page).toHaveURL(/\/#ask$/);
  await page.getByLabel("个人中心").click();
  await page.locator("input[name=nickname]").fill("新昵称测试");
  await page.getByText("修改昵称").click();
  await expect(page.locator("main .heading")).toContainText("新昵称测试");
  await page.getByText("退出登录").click();
  await expect(page.getByLabel("选购需求")).toHaveValue("");
  await page.goto("/#credits");
  await page.locator("input[name=username]").fill(credentials.username);
  await page.locator("input[name=password]").fill(credentials.password);
  await page.locator("main form button").click();
  await expect(page.locator(".credit-wallet h2")).toHaveText("可用 3 次");
  await page.goto("/#admin");
  await page.getByText("返回首页").click();
  await expect(page.locator("input[name=text]")).toHaveValue("");
  await expect(page.locator("nav .active")).toHaveText("选购助手");
  expect(sent).toEqual([]);
});

test("社区草稿编辑、发布、检索、收藏和撤回", async ({ page }) => {
  await page.goto("/#write");
  await register(page);
  const title = "本机选购回归-" + randomUUID().slice(0, 8);
  await page.getByPlaceholder("标题").fill(title);
  await page.locator("textarea[name=body]").fill("这是一条本机自动化测试笔记，检查通勤耳机选购时的佩戴体验与预算。");
  await page.locator("select[name=status]").selectOption("draft");
  await page.getByText("提交", { exact: true }).click();
  await expect(page.locator("main")).toContainText(title);
  await page.getByText("编辑", { exact: true }).click();
  await expect(page.getByPlaceholder("标题")).toHaveValue(title);
  await page.locator("select[name=status]").selectOption("publish");
  await page.getByText("提交", { exact: true }).click();
  await expect(page.getByText("撤回文章")).toBeVisible();
  try {
    await page.goto("/#community");
    await page.getByPlaceholder("搜索笔记").fill(title);
    await page.getByText(title, { exact: true }).click();
    await page.getByText("保存笔记", { exact: true }).click();
    await page.getByText("取消保存笔记", { exact: true }).click();
    await expect(page.getByText("保存笔记", { exact: true })).toBeVisible();
  } finally {
    await page.goto("/#me/posts");
    await page.getByText("撤回文章").click();
    await expect(page.getByText("撤回文章")).toHaveCount(0);
  }
  const feed = await (await page.request.get("/api/community/feed?q=" + encodeURIComponent(title))).json();
  expect(feed).toEqual([]);
});

test("反馈工单修改、刷新和撤回", async ({ page }) => {
  await page.goto("/#me/tickets");
  await register(page);
  await page.locator("select[name=kind]").selectOption("建议反馈");
  await page.getByPlaceholder("请描述问题").fill("本地回归，建议展示选购报价的来源和采集时间");
  await page.getByText("提交工单").click();
  page.once("dialog", d => d.accept("本地回归，已补充报价卡的具体位置"));
  await page.getByText("修改", { exact: true }).click();
  await expect(page.getByText("本地回归，已补充报价卡的具体位置")).toBeVisible();
  await page.reload();
  page.once("dialog", d => d.accept());
  await page.getByText("撤回工单").click();
  await expect(page.getByText("暂无记录")).toBeVisible();
});

test("领取决策券、折价下单、模拟支付与刷新到账", async ({ page }) => {
  await page.goto("/#credits");
  await register(page);
  await page.getByText("去领券").click();
  const claim = page.getByRole("button", { name: "领取优惠券" }).first();
  await claim.click({ timeout: 8000 });
  await expect(page.getByText("已参与").first()).toBeDisabled({ timeout: 15000 });
  await page.getByText("购买决策额度").click();
  await page.getByLabel("套餐抵扣券").selectOption({ index: 1 }, { timeout: 10000 });
  const plan = page.locator(".credit-plans .panel").first();
  await expect(plan.locator("del")).toBeVisible();
  const price = await plan.locator("strong").innerText();
  await plan.getByText("创建订单").click();
  await expect(page.locator(".credit-order b")).toContainText(price);
  await page.getByText("模拟支付", { exact: true }).click();
  await expect(page.locator(".credit-wallet h2")).toHaveText("可用 23 次", { timeout: 18000 });
  await page.reload();
  await expect(page.locator(".credit-order")).toContainText("已到账");
  await expect(page.getByLabel("套餐抵扣券").locator("option")).toHaveCount(1);
  await expect(page.locator(".credit-wallet h2")).toHaveText("可用 23 次");
});

test("真实热榜跳转到商品详情，登录后仅预填问题", async ({ page }) => {
  const hot = await (await page.request.get("/api/community/hot")).json();
  test.skip(!hot.length, "最近 24 小时没有调研商品");
  await page.goto("/#community");
  await page.locator(".hot-track a").first().click();
  const link = page.locator(".external-offer a");
  const id = new URL(page.url()).hash.split("/")[1];
  const detail = await (await page.request.get("/api/community/hot/" + id)).json();
  expect(detail.url).toMatch(/^https:\/\//);
  await expect(link).toHaveAttribute("href", detail.url);
  await expect(link).toContainText(detail.channel);
  const href = await link.getAttribute("href");
  await page.getByText("让 AI 帮我分析").click();
  await register(page);
  await expect(page.locator("input[name=text]")).toHaveValue("请分析这款商品是否值得购买 " + href);
  await expect(page.getByText("可用 3 次", { exact: false })).toBeVisible();
  await expect(page.locator(".bubble")).toHaveCount(0);
});
