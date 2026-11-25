import { test, expect, type Page } from "@playwright/test";

test.use({ actionTimeout: 7000 });
test("example composer and responsive layout", async ({ page }) => {
  await page.goto("/");
  for (const width of [1280, 390]) {
    await page.setViewportSize({ width, height: 820 });
    await expect(
      page.getByRole("heading", { name: "今天想买点什么？" }),
    ).toBeVisible();
    await expect(page.locator(".landing")).not.toContainText("耳机");
    await expect(page.getByText("智能选购", { exact: true })).toBeVisible();
    await page.getByRole("button", { name: "按预算选" }).click();
    await expect(page.getByRole("textbox")).toHaveValue(/800/);
    expect(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= window.innerWidth,
      ),
    ).toBe(true);
    await page.getByRole("button", { name: "新建会话" }).click();
    await expect(page.getByRole("textbox")).toHaveValue("");
  }
});

async function register(page: Page) {
  await page.goto("/");
  await page.getByRole("button", { name: "登录", exact: true }).click();
  await page.getByRole("button", { name: "注册账号" }).click();
  const dialog = page.getByRole("dialog");
  const data = { username: "pb" + Date.now(), password: "654321" };
  await dialog.getByLabel("用户名").fill(data.username);
  await dialog.getByLabel("密码").fill(data.password);
  await dialog.getByText("注册账号", { exact: true }).last().click();
  await page.getByText("已保存", { exact: true }).click();
  await page.getByText("按预算选").click();
  await page.getByLabel("发送").click();
  await page.getByText("同意云端处理", { exact: true }).click();
  await expect(dialog).toHaveCount(0);
  await expect(page.getByLabel("选购需求")).toHaveValue(/800/);
  return data;
}

test("edit during research and stop the replacement", async ({ page }) => {
  test.skip(!process.env.PB_TEST_PASSWORD);
  await register(page);
  for (const price of [800, 600]) {
    await page.getByLabel("选购需求").fill("慢速测试 预算" + price);
    await page.getByLabel("发送").click();
    await expect(page.locator(".user").last()).toHaveText(
      "慢速测试 预算" + price,
    );
  }
  await expect(page.locator(".line").first()).toContainText("条件已更新");
  await page.getByRole("button", { name: "停止", exact: true }).click();
  await expect(page.locator(".line").last()).toContainText("已停止研究");
});

test("account history, cross-device edits, privacy and deletion", async ({
  page,
  browser,
}) => {
  test.skip(!process.env.PB_TEST_PASSWORD);
  const data = await register(page);
  await page.getByLabel("发送").click();
  await expect(page.locator(".answer")).toContainText("核对甲款");
  await expect(page.locator(".compare")).toContainText("549");
  const url = page.url();
  const other = await browser.newPage({
    viewport: { width: 390, height: 844 },
  });
  await other.goto(url);
  const dialog = other.getByRole("dialog");
  await dialog.getByLabel("用户名").fill(data.username);
  await dialog.getByLabel("密码").fill(data.password);
  await dialog.getByRole("button", { name: "登录", exact: true }).click();
  await expect(other.locator(".answer")).toContainText("核对甲款");
  await other.getByText("编辑", { exact: true }).click();
  await other.getByLabel("预算", { exact: true }).fill("600");
  await other.getByText("提交修改").click();
  await expect(other.locator(".answer").last()).toContainText("甲超预算");
  await expect(other.locator(".compare")).toHaveCount(1);
  expect(
    await other.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBe(true);
  if (process.env.PB_SCREENSHOTS)
    await other.screenshot({
      path: process.env.PB_SCREENSHOTS + "/mobile.png",
      fullPage: true,
    });
  await other.close();
  await page.reload();
  await expect(page.locator(".answer")).toHaveCount(2);
  await page.getByLabel("选购需求").fill("私人草稿");
  await page.getByRole("button", { name: "新建会话" }).click();
  await expect(page.getByLabel("选购需求")).toHaveValue("");
  await page.getByLabel("搜索会话").fill("地铁");
  await page.locator(".recent button").first().click();
  await expect(page.getByLabel("选购需求")).toHaveValue("私人草稿");
  await page.getByLabel(/管理 通勤/).click();
  await page.getByLabel("会话标题").fill("我的耳机");
  await page.getByText("保存标题").click();
  await page.getByLabel("管理 我的耳机").click();
  await page.getByText("删除会话", { exact: true }).click();
  await page.getByText("确认永久删除").click();
  await expect(page.locator(".user")).toHaveCount(0);
  await page.getByRole("button", { name: "个人中心", exact: true }).click();
  await page.getByLabel("昵称").fill("新昵称");
  await page.getByText("保存资料").click();
  await expect(page.getByText("设置已保存")).toBeVisible();
  await page.getByText("退出登录").click();
  await expect(page.getByText("登录", { exact: true })).toBeVisible();
});

test("guest draft survives login and switching preserves a pending question", async ({
  page,
}) => {
  test.skip(!process.env.PB_TEST_PASSWORD);
  await page.goto("/");
  const text = "追问测试 戴耳机听不清";
  await page.getByLabel("选购需求").fill(text);
  await page.getByLabel("发送").click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("用户名").fill("fixture");
  await dialog.getByLabel("密码").fill("fixture-local-user");
  await dialog.getByRole("button", { name: "登录", exact: true }).click();
  await expect(dialog).toHaveCount(0);
  await expect(page.getByLabel("选购需求")).toHaveValue(text);
  await page.getByLabel("发送").click();
  await expect(page.getByText("谁听不清？")).toBeVisible();
  await page.getByRole("button", { name: "新建会话" }).click();
  await page.getByLabel("搜索会话").fill("追问测试");
  await page.locator(".recent button").first().click();
  await expect(page.getByText("谁听不清？")).toBeVisible();
  await page.getByRole("button", { name: "跳过", exact: true }).click();
  await expect(page.locator(".user")).toHaveCount(2);
  await expect(page.locator(".answer")).toHaveCount(2);
});

test("cloud selection, refresh and evidence", async ({ page }) => {
  test.skip(
    process.env.LIVE_MODEL !== "1",
    "Explicit opt-in for paid cloud requests",
  );
  await register(page);
  await page.getByRole("button", { name: "发送" }).click();
  await expect(page.getByRole("button", { name: "停止" })).toBeVisible();
  await page.reload();
  await expect(page.locator(".answer")).toBeVisible({ timeout: 185000 });
  await expect(page.locator(".answer")).toContainText("150");
  await expect(page.locator(".card summary").first()).toContainText("699");
  await page.locator(".card summary").first().click();
  await expect(page.locator(".card").first()).toContainText("未计入");
  await expect(page.locator(".compare")).toContainText("户外通话");
  await expect(page.locator(".compare")).toContainText("乙款标准版");
  await expect(page.getByText("Runtime Trace")).toHaveCount(0);
  await page.setViewportSize({ width: 390, height: 844 });
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= window.innerWidth,
    ),
  ).toBe(true);
  await page.getByRole("button", { name: "新建会话" }).click();
  await expect(page.locator("article")).toHaveCount(0);
});

test("purchase, saved advice, confirmed hint and redacted feedback", async ({
  page,
}) => {
  test.skip(!process.env.PB_TEST_PASSWORD);
  await register(page);
  const click = async (name: string) =>
    page.getByRole("button", { name, exact: true }).first().click();
  const shot = async (name: string) => {
    if (process.env.PB_SCREENSHOTS)
      await page.screenshot({
        path: process.env.PB_SCREENSHOTS + "/" + name + ".png",
      });
  };
  await page.getByLabel("发送").click();
  await expect(page.locator(".answer")).toContainText("核对甲款");
  await click("有帮助");
  await expect(
    page.getByRole("button", { name: "有帮助", exact: true }),
  ).toHaveAttribute("aria-pressed", "true");
  await click("保存方案");
  await expect(page.getByText("已存方案")).toBeVisible();
  await page.locator(".card summary").first().click();
  await click("收藏商品");
  await expect(page.getByText("已收藏", { exact: true }).first()).toBeVisible();
  await page.locator(".card summary").nth(1).click();
  await click("收藏内容");
  await expect(page.locator(".item").getByText("已收藏").first()).toBeVisible();
  await click("记为已购");
  await page.getByLabel("实付金额（元）").fill("555.15");
  await page.getByLabel("私人使用笔记").fill("私人夹头笔记");
  await shot("purchase");
  await click("确认保存");
  await expect(page.getByText("已记录 · 已购买")).toBeVisible();
  await click("纠错");
  await page.getByLabel("纠错类型").selectOption("price");
  await page.getByLabel("对应记录").selectOption({ index: 1 });
  await page.getByLabel("问题说明").fill("报价不同 13812345678");
  await click("确认提交");
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await page.getByLabel("选购需求").fill("耳机修好了，暂时不用买了");
  await page.getByLabel("发送").click();
  await click("确认决定 · 无需购买");
  await click("确认保存");
  await expect(page.getByText("已记录 · 无需购买")).toBeVisible();
  await click("我的关注");
  await expect(page.getByText("取消收藏")).toBeVisible();
  await page.getByRole("button", { name: /内容 · 1/ }).click();
  await click("取消收藏");
  await expect(page.getByText("在口碑片段下收藏使用经验")).toBeVisible();
  await click("个人中心");
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByRole("button", { name: /已购物品/ }).click();
  await expect(page.getByText("私人夹头笔记")).toBeVisible();
  await expect(page.locator(".personal-entry").first()).toContainText("555.15");
  await shot("records");
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBe(true);
  await click("添加物品");
  await page.getByLabel("物品名称").fill("手工陶杯");
  await page.getByLabel("购买日期").fill("2026-01-02");
  await click("确认保存");
  await expect(page.getByText("手工陶杯", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: /我的决定/ }).click();
  await page.getByText(/变更历史 · 1/).click();
  await expect(page.locator(".personal-entry details")).toContainText("已购买");
  await page.getByRole("button", { name: /选购方案/ }).click();
  await click("查看方案");
  await expect(page.getByRole("dialog").locator(".compare")).toContainText(
    "549",
  );
  await page.setViewportSize({ width: 1366, height: 920 });
  await page.goto("/admin/feedback");
  await page.getByLabel("账号").fill("tester");
  await page.getByLabel("密码").fill(process.env.PB_TEST_PASSWORD!);
  await click("登录");
  await expect(page.getByText("当月有效帮助用户").locator("..")).toContainText(
    "1 人",
  );
  await shot("feedback");
  await page.getByRole("link", { name: "价格", exact: true }).click();
  await expect(page.getByText(/报价不同/)).toBeVisible();
  await expect(page.locator("body")).not.toContainText("13812345678");
  await expect(page.locator("body")).not.toContainText("私人夹头笔记");
  await expect(page.getByText("原始证据编号").locator("..")).toContainText(
    /O[0-9]/,
  );
  await expect(page.getByText("查看原始工具调用")).toBeVisible();
  await page.getByText("打开关联工单").click();
  await expect(page.getByText("价格纠错 · 待分派")).toBeVisible();
  await page.getByText("核对原始反馈、证据与工具调用").click();
  await page.getByText("查看完整研究与证据").click();
  await expect(
    page.getByRole("heading", { name: "选购决策详情" }),
  ).toBeVisible();
});

test("operations review, delivery and appeal across separate accounts", async ({
  page,
  browser,
}) => {
  test.skip(!process.env.PB_TEST_PASSWORD);
  const click = (p: Page, name: string) =>
    p.getByRole("button", { name, exact: true }).click();
  await register(page);
  await click(page, "个人中心");
  await click(page, "提交隐私请求");
  await page.getByLabel("请求说明").fill("如何查看个人消费记录");
  await click(page, "确认提交");
  await expect(page.getByText(/数据查阅请求 · 待分派/)).toBeVisible();
  const owner = await browser.newPage({
    viewport: { width: 1366, height: 900 },
  });
  const reviewer = await browser.newPage();
  async function admin(p: Page, url: string, name: string) {
    await p.goto(url);
    await p.getByLabel("账号").fill(name);
    await p.getByLabel("密码").fill(process.env.PB_TEST_PASSWORD!);
    await click(p, "登录");
  }
  await admin(owner, "/admin/staff", "tester");
  await owner.getByLabel("成员账号").fill("reviewer");
  await owner.getByLabel("初始密码").fill(process.env.PB_TEST_PASSWORD!);
  await owner.getByLabel("岗位角色").selectOption("reviewer");
  await owner.getByLabel(/允许查看脱敏/).check();
  await owner.getByLabel("操作原因").fill("独立复核");
  await click(owner, "创建成员");
  await expect(owner.getByRole("cell", { name: "reviewer" })).toBeVisible();
  await owner.getByRole("link", { name: "工单中心" }).click();
  await owner
    .locator("tbody tr")
    .filter({ hasText: "数据查阅请求" })
    .getByRole("link")
    .click();
  const ticket = owner.url();
  async function move(p: Page, button: string) {
    await p.getByLabel("操作原因").fill("核验完成");
    await click(p, button);
  }
  await move(owner, "分派");
  await owner.getByLabel("答复内容").fill("在个人中心打开我的消费即可查看。");
  await owner.getByLabel("影响范围").fill("本人账号");
  await move(owner, "提交复核");
  await expect(owner.getByText(/需要另一位管理员/)).toBeVisible();
  await admin(reviewer, ticket, "reviewer");
  await expect(reviewer.getByRole("link", { name: "后台成员" })).toHaveCount(0);
  await move(reviewer, "复核通过");
  await expect(reviewer.getByText(/数据查阅请求 · 待发布/)).toBeVisible();
  await owner.reload();
  await expect(owner.getByRole("button", { name: "发布答复" })).toBeVisible();
  if (process.env.PB_SCREENSHOTS)
    await owner.screenshot({
      path: process.env.PB_SCREENSHOTS + "/publish.png",
    });
  await move(owner, "发布答复");
  await expect(owner.getByText(/数据查阅请求 · 已发布/)).toBeVisible();
  await page.reload();
  await expect(
    page.getByText("在个人中心打开我的消费即可查看。"),
  ).toBeVisible();
  await click(page, "提出申诉");
  await page.getByLabel("申诉原因").fill("还需要查看消费决定历史");
  await click(page, "确认提交");
  await expect(page.getByText(/数据查阅请求 · 待分派/)).toBeVisible();
  await owner.reload();
  await expect(owner.getByText(/还需要查看消费决定历史/)).toBeVisible();
  await owner.getByRole("link", { name: "审计记录" }).click();
  await owner.getByLabel("全部操作").selectOption("changes");
  await click(owner, "查询");
  await expect(owner.getByRole("cell", { name: /用户申诉/ })).toBeVisible();
  await owner.close();
  await reviewer.close();
});

test("category memory, session override and deletion", async ({ page }) => {
  test.skip(!process.env.PB_TEST_PASSWORD);
  await register(page);
  await page.getByRole("button", { name: "启用记忆" }).click();
  await expect(page.getByText("记住我的选购偏好")).toHaveCount(0);
  await page.goto("/profile");
  await page.getByText("添加记忆").click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("记忆内容").fill("排除入耳式");
  await dialog.getByLabel("类型").selectOption("hard");
  await dialog.getByText("保存记忆").click();
  await expect(page.locator(".memory-item")).toContainText("排除入耳式");
  await page.goto("/");
  await page.getByLabel("选购需求").fill("给我自己选耳机，预算800");
  await page.getByLabel("发送").click();
  await expect(page.locator(".answer")).toContainText("核对甲款");
  await expect(page.locator(".memory-applied")).toContainText("排除入耳式");
  await page.getByText("本次忽略", { exact: true }).click();
  await expect(page.locator(".memory-applied").last()).toContainText("已忽略");
  await expect(page.locator(".answer")).toHaveCount(2);
  await page.goto("/profile");
  await page.setViewportSize({ width: 390, height: 820 });
  await page.locator(".memory-item").click();
  page.once("dialog", (d) => d.accept());
  await dialog.getByText("删除记忆").click();
  await expect(page.locator(".memory-item")).toHaveCount(0);
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= window.innerWidth,
    ),
  ).toBe(true);
});

test("community reference stays separate from shopping input", async ({
  page,
}) => {
  await page.goto("/");
  const nav = page.getByRole("navigation", { name: "主导航" });
  await page.getByLabel("选购需求").fill("通勤预算 800");
  await nav.getByText("社区").click();
  await expect(page.locator(".post-row")).toHaveCount(3);
  await expect(page.locator(".history")).toHaveCount(0);
  await page.getByRole("button", { name: "购物攻略", exact: true }).click();
  await expect(page.locator(".post-row")).toHaveCount(1);
  await page.getByLabel("搜索社区").fill("不存在");
  await page.getByText("清空筛选").click();
  await page.locator(".post-title").first().click();
  await expect(page.getByText("按我的需求分析")).toBeVisible();
  await page.getByText("按我的需求分析").click();
  await expect(page.getByLabel("选购需求")).toHaveValue("通勤预算 800");
  await expect(page.getByLabel("移除文章引用")).toContainText(
    "通勤耳机试了三副",
  );
  await page.getByLabel("移除文章引用").click();
  await page.goBack();
  await page.reload();
  await expect(page.getByText("按我的需求分析")).toBeVisible();
  await nav.getByText("AI 选购").click();
  await page.getByLabel("选购需求").fill("原来的草稿");
  await nav.getByText("社区").click();
  await page.getByText("写分享").click();
  await expect(page.getByRole("dialog")).toContainText("登录");
  await page.getByRole("button", { name: "关闭", exact: true }).click();
  for (const width of [1280, 390, 320]) {
    await page.setViewportSize({ width, height: 820 });
    expect(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    ).toBe(true);
  }
  await nav.getByText("AI 选购").click();
  await expect(page.getByLabel("选购需求")).toHaveValue("原来的草稿");
  await page.getByRole("button", { name: /深度研究/ }).click();
  await expect(page.getByRole("dialog")).toContainText("标准选购流程");
});

test("planned features stay separate from real favorites and private decisions", async ({
  page,
}) => {
  test.skip(!process.env.PB_TEST_PASSWORD);
  await register(page);
  await page.getByLabel("发送").click();
  await expect(page.locator(".answer")).toContainText("核对甲款");
  await page.getByRole("button", { name: "分享决策" }).click();
  await expect(page.getByLabel("正文")).toHaveValue("");
  await page.getByText("插入建议结论").click();
  await expect(page.getByLabel("正文")).toHaveValue(/核对甲款/);
  await expect(page.getByLabel("内容来源")).toHaveValue("AI 辅助");
  await page.getByRole("button", { name: "关闭", exact: true }).click();
  const nav = page.getByRole("navigation", { name: "主导航" });
  const sid = page.url();
  await page.getByLabel("选购需求").fill("保留这一句");
  await nav.getByText("社区").click();
  await page.getByRole("button", { name: "收藏", exact: true }).first().click();
  await expect(page.getByText("已收藏", { exact: true })).toBeVisible();
  await nav.getByText("我的关注").click();
  await page.getByRole("button", { name: "社区收藏" }).click();
  await expect(page.locator(".post-row")).toHaveCount(1);
  await page.getByRole("button", { name: "追踪与提醒" }).click();
  await expect(page.locator(".tracking")).toContainText("当前不会启动追踪");
  await nav.getByText("个人中心").click();
  await expect(page.getByText("我的分享")).toBeVisible();
  await nav.getByText("AI 选购").click();
  await expect(page).toHaveURL(sid);
  await expect(page.getByLabel("选购需求")).toHaveValue("保留这一句");
});

test("publish a saved draft, comment, moderate and withdraw", async ({
  page,
  browser,
}) => {
  test.skip(!process.env.PB_TEST_PASSWORD);
  await register(page);
  await page.goto("/community");
  await page.getByText("写分享").click();
  await page.getByLabel("标题").fill("日常通勤怎么挑背包");
  await page.getByLabel("正文").fill("先试背，再选颜色。");
  await page.getByText("保存草稿").click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await page.goto("/profile");
  await page.getByText("继续编辑", { exact: true }).click();
  await expect(page.getByLabel("正文")).toHaveValue("先试背，再选颜色。");
  await page.getByText("预览分享").click();
  await page.getByText("确认发布").click();
  await expect(page.locator(".reader h1")).toHaveText("日常通勤怎么挑背包");
  const url = page.url();
  await page.getByLabel("评论内容").fill("背负系统很重要");
  await page.getByText("发表评论").click();
  await expect(page.locator(".comment-entry")).toContainText("背负系统很重要");
  const admin = await browser.newPage();
  await admin.goto(new URL("/admin/community", url).href);
  await admin.getByLabel("账号").fill("tester");
  await admin.getByLabel("密码").fill(process.env.PB_TEST_PASSWORD!);
  await admin.getByRole("button", { name: "登录" }).click();
  const card = admin
    .locator("details")
    .filter({ hasText: "日常通勤怎么挑背包" });
  await card.locator("summary").click();
  await card.getByLabel("处理理由").fill("需要复核");
  await card.getByText("下架内容").click();
  await expect(card).toContainText("已下架");
  await page.goto("/profile");
  await page.getByText("申诉", { exact: true }).click();
  await page.getByLabel("说明理由").fill("自购分享");
  await page.getByRole("dialog").getByText("提交", { exact: true }).click();
  await expect(page.getByText(/申诉处理中/)).toBeVisible();
  await admin.reload();
  await card.locator("summary").click();
  await expect(card).toContainText("自购分享");
  await card.getByLabel("处理理由").fill("通过复核");
  await card.getByText("恢复公开").click();
  await expect(card).not.toContainText("已下架");
  await admin.close();
  await page.reload();
  await page
    .locator(".comment-entry")
    .filter({ hasText: "日常通勤怎么挑背包" })
    .getByText("撤回", { exact: true })
    .click();
  await page.getByRole("button", { name: "确认撤回" }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await page.goto(url);
  await expect(page.getByText("这篇分享暂时无法访问。")).toBeVisible();
});

test("PostgreSQL catalog comparison and admin links", async ({ page }) => {
  test.skip(process.env.PB_TEST_CATALOG !== "1");
  await register(page);
  await page.getByLabel("选购需求").fill("对比青禾 2 和方糖 7 两款手机的 256GB 版");
  await page.getByLabel("发送").click();
  const table = page.getByRole("table", { name: "商品对比" });
  await expect(table).toContainText("256 GB");
  await expect(table).toContainText("夜景抓拍");
  await expect(table).toContainText("1,995");
  await expect(page.locator(".answer")).toContainText("建议比较");
  await expect(page.locator(".needs")).toContainText("手机");
  await expect(page.locator(".card").first()).not.toContainText("入耳式");
  await page.locator(".card summary").first().click();
  await expect(page.locator(".card").first()).toContainText("模拟核验");
  await expect(page.locator(".card").first()).toContainText("模拟口碑库");
  await expect(page.locator(".card a[href^=http]")).toHaveCount(0);
  await page.setViewportSize({width:390,height:844});
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  await page.reload();
  await expect(table).toContainText("1,995");
  await page.setViewportSize({width:1366,height:850});
  await page.goto("/admin/products");
  await page.getByLabel("账号").fill("tester");
  await page.getByLabel("密码").fill(process.env.PB_TEST_PASSWORD!);
  await page.getByRole("button", { name: "登录" }).click();
  await page.getByLabel("全部品类").selectOption("手机");
  await page.getByRole("button", { name: "查询" }).click();
  await page.getByText("demo01-phone-04-s1 · 序光 青禾 2 256GB").click();
  await expect(page.locator(".biz")).toContainText("5400 mAh");
  await page.getByText("决策详情").first().click();
  await expect(page.getByText("研究依据 · 当时快照")).toBeVisible();
  await expect(page.locator(".biz")).toContainText("demo01");
});

test("v0.3.3 personal model, version comparison and task detail", async ({ page, browser }) => {
  test.skip(!process.env.PB_TEST_PASSWORD || process.env.PB_TEST_CATALOG==="1");
  await register(page);
  await page.goto("/profile");
  await page.setViewportSize({width:390,height:830});
  await page.getByText("添加个人 API").click();
  await page.getByLabel("配置名称").fill("备用模型");
  await page.getByLabel("Base URL").fill("https://example.invalid/v1");
  await page.getByLabel("模型 ID").fill("personal-test");
  await page.getByLabel("API Key").fill("smoke-test-key");
  await page.getByText("保存配置",{exact:true}).click();
  await expect(page.getByText("备用模型",{exact:true})).toBeVisible();
  await expect(page.locator("body")).not.toContainText("smoke-test-key");
  page.once("dialog", d=>d.accept());
  await page.getByText("设为默认",{exact:true}).click();
  await expect(page.locator(".profile-option").filter({hasText:"备用模型"})).toContainText("新会话默认");
  await page.goto("/");
  await expect(page.getByLabel("选购模型")).not.toHaveValue("");
  await page.getByLabel("选购需求").fill("预算800元 非入耳耳机");
  await page.getByLabel("选购模型").selectOption("");
  await page.getByLabel("发送").click();
  await expect(page.locator(".answer")).toContainText("核对甲款");
  await page.getByLabel("选购需求").fill("保留草稿");
  page.once("dialog", d=>d.accept());
  await page.getByLabel("选购模型").selectOption({index:1});
  await expect(page.getByLabel("选购需求")).toHaveValue("保留草稿");
  await expect(page.getByLabel("选购模型")).not.toHaveValue("");
  await page.reload();
  await expect(page.getByLabel("选购模型")).not.toHaveValue("");
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
  const admin=await browser.newPage();
  await admin.goto(new URL("/admin/agent-configs",page.url()).href);
  await admin.getByLabel("账号").fill("tester");
  await admin.getByLabel("密码").fill(process.env.PB_TEST_PASSWORD!);
  await admin.getByRole("button",{name:"登录"}).click();
  await expect(admin.getByText("Token 上限", { exact: false })).toHaveCount(0);
  await admin.getByRole("button",{name:"Product Search",exact:true}).click();
  await admin.getByLabel(/本角色每轮工具次数上限/).fill("10");
  await admin.getByRole("button",{name:"Research Agent",exact:true}).click();
  await expect(admin.getByLabel(/本角色每轮工具次数上限/)).toHaveAttribute("placeholder","8");
  await admin.getByRole("button",{name:"Coordinator",exact:true}).click();
  await admin.getByLabel("版本名称").fill("模拟对照");
  await admin.getByLabel("补充 Prompt").fill("先比较规格再给结论");
  const threshold = admin.getByLabel("连续失败阈值");
  await threshold.fill("0");
  await expect(admin.getByText("保存为新版本")).toBeDisabled();
  await threshold.fill("1");
  await admin.getByLabel("治理工具").selectOption("search_products");
  await expect(threshold).not.toHaveValue("1");
  await expect(admin.locator("pre").last()).toContainText("口碑检索 · 连续失败阈值");
  await admin.getByText("保存为新版本").click();
  await expect(admin.getByText(/已保存为新版本/)).toBeVisible();
  await admin.getByRole("button",{name:"Product Search",exact:true}).click();
  await expect(admin.getByLabel(/本角色每轮工具次数上限/)).toHaveValue("10");
  await admin.getByRole("button",{name:"Coordinator",exact:true}).click();
  await admin.getByLabel("治理工具").selectOption("search_reviews");
  await expect(threshold).toHaveValue("1");
  const candidate = await admin.getByLabel("查看版本").inputValue();
  await admin.setViewportSize({width:390,height:830});
  expect(await admin.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
  if (process.env.PB_SCREENSHOTS)
    await admin.locator(".agent-page fieldset").last().screenshot({path:process.env.PB_SCREENSHOTS+"/policy390.png"});
  await admin.getByText("对照评测 →").click();
  await admin.getByLabel("任务范围").selectOption("phone");
  await admin.getByText("开始评测").click();
  await expect(admin.getByText(/报告 ID.*已完成/)).toBeVisible({timeout:70000});
  await expect(admin.locator(".agent-scores")).toHaveCount(2);
  await admin.getByText(/通过 → 通过/).click();
  await expect(admin.getByText(/第 2 轮/).first()).toBeVisible();
  await admin.setViewportSize({width:390,height:830});
  expect(await admin.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
  await admin.goto(new URL("/admin/errors?days=all&tool=search_reviews",page.url()).href);
  await admin.getByRole("link",{name:"工具暂时不可用"}).first().click();
  await admin.getByText("隔离重执行").click();
  await admin.getByLabel("对照版本").selectOption(candidate);
  await admin.getByText("开始重执行").click();
  await expect(admin.locator(".rerun")).toContainText("候选版存在差异");
  await expect(admin.locator(".rerun")).toContainText("触发熔断");
  if (process.env.PB_SCREENSHOTS)
    await admin.locator(".rerun").screenshot({path:process.env.PB_SCREENSHOTS+"/compare390.png"});
  await admin.setViewportSize({width:390,height:830});
  expect(await admin.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
  await admin.close();
});

test("v0.3.5 last question, selection and bad case regression", async ({
  page,
}) => {
  test.skip(
    !process.env.PB_TEST_PASSWORD || process.env.PB_TEST_CATALOG === "1",
  );
  test.setTimeout(80000);
  await register(page);
  await page.getByLabel("选购需求").fill("预算800元 非入耳耳机");
  await page.getByLabel("发送").click();
  await page.getByLabel("编辑提问").click();
  await page.getByLabel("修改最后提问").fill("预算600元 非入耳耳机");
  await page.getByText("保存并发送").click();
  await expect(page.getByLabel("回答版本", { exact: true })).toHaveText(
    "2 / 2",
  );
  await page.getByLabel("上一个回答版本").click();
  await expect(page.getByLabel("回答版本", { exact: true })).toHaveText(
    "1 / 2",
  );
  await page.reload();
  await expect(page.locator(".user")).toHaveText("预算800元 非入耳耳机");
  page.once("dialog", (d) => d.accept());
  await page.getByRole("button", { name: "重新生成", exact: true }).click();
  await expect(page.getByLabel("回答版本", { exact: true })).toHaveText(
    "3 / 3",
  );
  const check = async (name: string) => {
    for (const width of [1366, 390]) {
      await page.setViewportSize({ width, height: 840 });
      if (width === 390 && name === "answers")
        await page.getByRole("button", { name: "收起会话" }).click();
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
  await check("answers");
  await page.getByLabel("选购需求").fill("继续比较");
  await page.getByLabel("发送").click();
  await expect(page.locator(".answer")).toHaveCount(2);
  await expect(page.getByLabel("编辑提问")).toHaveCount(1);
  await page.getByText(/查看其他回答/).click();
  await page.getByRole("button", { name: "备选 2" }).click();
  await expect(page.locator(".past-answers .user")).toContainText("600元");
  await page.goto("/admin/errors?days=all&tool=search_reviews");
  await page.getByLabel("账号").fill("tester");
  await page.getByLabel("密码").fill(process.env.PB_TEST_PASSWORD!);
  await page.getByRole("button", { name: "登录" }).click();
  await page.getByRole("link", { name: "工具暂时不可用" }).first().click();
  await page.getByText("加入失败案例").click();
  await page.getByLabel("错误类型").selectOption("工具调用");
  await page.getByText("填入两轮比价示例").click();
  await expect(page.getByText("纳入回归集")).toBeDisabled();
  await page.getByLabel(/已复核模拟数据/).check();
  await check("case");
  await page.getByText("纳入回归集").click();
  await page.getByText("单题回归 →").first().click();
  await expect(page.getByLabel("任务范围")).toHaveValue(/^bc-/);
  await page.getByText("开始评测").click();
  await expect(page.getByText(/报告 ID.*已完成/)).toBeVisible({
    timeout: 35000,
  });
  await page
    .locator("summary")
    .filter({ hasText: /工具调用.*通过/ })
    .first()
    .click();
  await expect(page.getByText(/第 2 轮/).first()).toBeVisible();
  await page.getByRole("link", { name: "失败案例" }).click();
  await expect(page.getByText(/模拟通过 · 查看报告/).first()).toBeVisible();
});
