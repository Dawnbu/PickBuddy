<div align="center">

<img src="docs/images/pickbuddy.png" width="74" height="74" alt="">

<h1>PickBuddy</h1>

<p><strong>多 Agent 智能选购助手与电商社区</strong></p>

<p>按预算研究商品，结合社区使用体验，跳转原站核对报价。</p>

<a href="pickbuddy-agent/"><img alt="Python 3.13" src="https://img.shields.io/badge/Python-3.13-087D70?style=flat-square"></a>
<a href="pickbuddy-server/"><img alt="Java 21" src="https://img.shields.io/badge/Java-21-487A36?style=flat-square"></a>
<a href="pickbuddy-web/"><img alt="React 19" src="https://img.shields.io/badge/React-19-256998?style=flat-square"></a>
<a href="LICENSE"><img alt="MIT License" src="https://img.shields.io/badge/License-MIT-66558C?style=flat-square"></a>

<p>
  <a href="#核心功能">核心功能</a>　·
  <a href="#快速开始"><strong>快速开始</strong></a>　·
  <a href="#配置模型">模型配置</a>　·
  <a href="docs/README.md">使用手册</a>
</p>

<img src="docs/images/assistant.png" width="100%" alt="PickBuddy 选购助手初始界面，包含模型选择、历史对话搜索和提问区">

</div>

## 核心功能

**PickBuddy** 是一个可以本地部署的智能消费决策平台。你可以直接向助手描述需求，也可以从商品页或社区笔记发起选购。助手会比较符合条件的商品，解释各自的取舍，并附上可核对的价格明细和评测原文。

默认打开[选购社区](http://127.0.0.1:8027/#community)。v0.5 测试版只接入京东商品，套餐采用模拟支付。外部商品价格为采集时的参考价，最终以原站为准。下文的门店比价和实物交易属于保留的商城演示模式。

### AI 选购助手

- **多 Agent 协作**　协调 Agent 根据预算、用途和规格拆分任务，让商品检索与评测检索并行进行。遇到影响选择的关键信息缺口，助手会追问或补查。
- **京东商品与社区热榜**　关键词搜索和指定商品查询分别使用 JustOneAPI 搜索和详情接口。每轮复用首次检索结果，不调用额外的批量价格接口。社区按近 24 小时调研人数显示热门商品，浏览详情不调用商品 API。
- **决策额度**　新账号有 3 次体验额度，可领限量券购买测试套餐。一次决策完成后扣 1 次，回答澄清不重复计次，失败或取消退回预留额度。
- **跨店比价（商城演示模式）**　同款商品按门店和规格分别核价。展开「到手价明细」，可以看到标价、运费和自己已领取的可用优惠券，尚未领到的券不会提前抵扣。
- **知识库与引用**　通过 BM25 和 Milvus 检索站内资料，引用前复核文章版本和作者授权。只想了解选购方法时，也可以单独查阅知识库。
- **多层记忆**　追问时延续已确认的条件。开启长期记忆后，Memory Agent 可以跨会话保留偏好和使用经历。每条记忆都能查看来源、修改或删除，提问时也能临时忽略。
- **选购方案**　修改条件后可以回看不同版本的回答。保存方案时一并保留规格、门店、报价和引用，方便之后决定购买、暂缓或继续使用已有物品。

[如何发起选购](docs/shopping.md#向助手提问) · [管理助手记忆](docs/shopping.md#管理助手记忆) · [保存方案与决定](docs/shopping.md#保存决定与反馈)

### 商城与社区（商城演示模式）

商城提供 **24 个大类、64 个细分品类**的演示数据，涵盖图书、服饰、床品、纸品、个护、家电和数码产品等。商品、报价和评测均由站内维护。

| 模块 | 主要功能 |
| --- | --- |
| [商品与门店](docs/shopping.md#找商品和比较价格) | 按品类、价格和库存筛选，合并同款报价，查看历史价格，订阅降价、补货和上新提醒 |
| [优惠与交易](docs/orders.md) | 领取优惠券、参加限时秒杀、按店结算、查看物流、确认收货、评价与退款 |
| [消费社区](docs/shopping.md#发布笔记和授权) | 发布关联商品的评测、关注作者、收藏和评论。作者可单独授权或撤销助手引用 |
| [商家工作台](docs/workspace.md#商家工作台) | 开店、管理店员、维护商品与库存、配置促销、发货和处理售后 |
| [平台管理](docs/workspace.md#平台管理) | 审核门店与商品、管理知识收录、核对发券结果、处理举报与工单 |

### Agent 运行与评测

在管理后台打开一次回答的 [Run Trace](docs/workspace.md#查看一次-agent-研究)，可以沿时间线查看每个 Agent 收到了什么任务、调用了哪些工具、哪一步发生重试，以及各步骤的耗时。

- **用量与费用**　每次模型请求单独记录服务商返回的 `usage`，展示输入、输出、缓存命中和推理 Token。缺失的用量单独标记，有适用单价时才估算费用。[计费规则](docs/workspace.md#费用如何计算)
- **配置与回归**　调整角色模型、提示词、工具权限和调用预算，用 RAG、Agent 端到端评测与失败案例对比不同配置，支持发布和回滚。[配置与评测指南](docs/workspace.md#配置与评测)

## 快速开始

以下步骤适用于 **Windows + PowerShell 7**。启动脚本在本机构建前端和 Java 包，Docker Desktop 在同一个 `pickbuddy` 项目中运行 web、server、agent、worker 和基础服务。

| 环境 | 需要安装 |
| --- | --- |
| 基础工具 | Git、PowerShell 7、Docker Desktop（Linux 容器） |
| [Agent 服务与 Worker](pickbuddy-agent/) | Python 3.13、uv |
| [Java 业务后端](pickbuddy-server/) | JDK 21、Maven |
| [React 前端](pickbuddy-web/) | Node.js 22.12+、npm |

### 获取项目

启动 Docker Desktop，等待引擎就绪。在 PowerShell 中运行以下命令。已有本地配置时会保留原文件。

```powershell
git clone https://github.com/Dawnbu/PickBuddy.git
cd PickBuddy
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

### 配置模型

**选购助手需要接入大模型。** 首次部署建议配置系统模型，供选购、偏好整理和会话摘要使用。仅浏览商城和体验模拟交易可以跳过这一步。

编辑项目根目录的 `.env`，按服务商提供的信息填写以下三项。[配置模板](.env.example) 默认使用火山方舟。

```dotenv
MODEL_BASE_URL=https://ark.cn-beijing.volces.com/api/v3
MODEL_ID=你的模型或接入点ID
ARK_API_KEY=你的API密钥
```

在根目录 `.env` 中设置 `JUSTONEAPI_TOKEN`，从 [JustOneAPI 控制台](https://dashboard.justoneapi.com/zh/login) 获取。有余额时发起商品检索可能产生真实费用。可选的 `TAVILY_API_KEY` 用于专业资料查询，默认关闭。参见[工具管理](docs/workspace.md#商品工具管理)。设置 `PB_LIVE_SEARCH=0` 后重启可切回商城演示模式。

其他服务需兼容 Chat Completions 并支持 JSON 对象输出。替换接口地址和模型 ID 即可，密钥变量仍用 `ARK_API_KEY`。地址保留版本路径，程序会自动追加 `/chat/completions`。

**使用个人 API Key**　登录后在「个人设置」开启站内研究授权，再到「模型设置」填写 HTTPS 接口根地址、模型 ID 和密钥。测试连接后，可设为新会话默认模型，也可以在已有对话顶部切换。[查看个人密钥的使用范围](docs/shopping.md#模型设置)

> [!IMPORTANT]
> 使用云端模型时，需求、相关对话与偏好、报价和授权资料片段会发送给所选服务。连接测试和正式调用都可能产生费用。请勿提交 `.env` 或在前端写入密钥。

### 启动并登录

在项目根目录执行以下命令。首次启动会下载依赖、构建应用、导入演示数据，并在后台建立知识索引。

```powershell
./deploy/start.ps1 -Rebuild
```

终端显示 `PickBuddy http://127.0.0.1:8027/` 后，打开 **[本地登录页](http://127.0.0.1:8027/#login)**。初始密码保存在 `.runtime/v04/accounts.md`，也可以自行注册。

| 身份 | 账号 | 本地入口 |
| --- | --- | --- |
| 买家 | `buyer` | [选购助手](http://127.0.0.1:8027/#ask) · [决策额度](http://127.0.0.1:8027/#credits) · [社区](http://127.0.0.1:8027/#community) |
| 商家（商城演示模式） | `merchant` | [商家中心](http://127.0.0.1:8027/#merchant) |
| 管理员 | `owner` | [平台管理](http://127.0.0.1:8027/#admin) · [助手轨迹](http://127.0.0.1:8027/#admin/runs) |

首次使用选购助手时，按提示开启站内研究，在顶部选择模型并确认数据用途。自动记忆可以单独开启。助手不会代你下单，演示环境中的支付、物流和退款均为模拟操作。

### 停止与重启

```powershell
# 停止服务，保留数据
./deploy/stop.ps1

# 再次启动
./deploy/start.ps1
```

修改根目录的 `.env` 后，依次执行上面两条命令。更新代码后，将启动命令换成 `./deploy/start.ps1 -Rebuild`。

## 本地数据与验证

- 默认的 Compose 项目为 `pickbuddy`，运行 web、server、agent、worker 和八个基础服务。应用入口仅绑定本机。更换项目名会切换数据卷，升级旧版本前请先备份，避免误用空库。不要运行带 `-v` 的清理命令删除原卷。
- 根目录 `.env`、`deploy/.env`、`.runtime/`、本地开发资料、数据库和日志不随代码发布。仅提交空密钥模板。调试时不要分享完整的 Compose 配置或请求记录。商品和专业搜索凭据只注入处理在线任务的 agent 容器。
- 在运行中的本机测试实例执行 `npm.cmd --prefix pickbuddy-web test`，浏览器回归使用模拟热榜，会新增本地测试账号和模拟订单。商城演示模式对应 `npm.cmd --prefix pickbuddy-web run test:market`。
- 在 `pickbuddy-agent` 下执行 `uv run --frozen python -m pytest tests/test_market_discovery.py tests/shopping/test_justoneapi.py`，使用模拟上游响应。Java 的 `DecisionFlowTest` 需要已迁移的本地 MySQL。先在仓库根目录运行 `. ./deploy/init.ps1`，再设置 `$env:PB_LIVE_SEARCH='1'` 并执行 `mvn.cmd -f pickbuddy-server/pom.xml test`，该测试的数据随事务回滚。

## 常见问题

<details>
<summary><strong>模型列表为空，或个人 Key 可以对话却没有自动整理记忆？</strong></summary>

系统模型需要同时配置 `MODEL_BASE_URL`、`MODEL_ID` 和 `ARK_API_KEY`。确认修改的是根目录的 `.env`，然后重启服务。

个人密钥只用于本人的选购与连接测试。自动整理偏好和生成摘要还需要启用相应授权，并由系统服务处理。使用独立摘要模型时，可设置同一服务下的 `SUMMARY_MODEL_ID`，留空则沿用 `MODEL_ID`。

</details>

<details>
<summary><strong>如何检查服务和知识索引是否就绪？</strong></summary>

```powershell
docker compose ps -a
Invoke-RestMethod http://127.0.0.1:8027/api/health
docker compose exec -T agent python -c "import httpx; print(httpx.get('http://127.0.0.1:8041/health').json())"
```

依次检查容器、商城和 Agent 服务。最后一条返回的 `docs` 是已完成索引的授权文章数。通过 `docker compose logs --tail 50 server agent worker` 检查应用日志。

如需额外建立方舟语义索引，请配置方舟接口和向量模型权限，在「平台管理 → 知识审核」选择「补建全部语义索引」并确认费用。

</details>

<details>
<summary><strong>升级或迁移时需要保留什么？</strong></summary>

保留 Docker 数据卷、根目录的 `.env` 和脚本生成的 `deploy/.env`。前者保存模型配置，后者保存基础设施凭据。

若使用自动生成的凭据加密密钥，请同时备份 `.runtime/v04/profiles.key`。若自行配置了 `PROFILE_MASTER_KEY`，请保留原密钥，否则已有的个人 API Key 将无法解密。

</details>

## 许可证

PickBuddy 基于 [MIT 许可证](LICENSE) 开源。
