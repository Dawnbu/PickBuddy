<h1 align="center">
  <img src="docs/images/pickbuddy.png" alt="" width="38" align="absmiddle">
  PickBuddy
</h1>

<p align="center">
  <strong>多 Agent 选购助手与电商社区</strong><br>
  比较到手价，查阅评测，保存选购方案。
</p>

<p align="center">
  <img alt="Version 0.4" src="https://img.shields.io/badge/version-v0.4-006C59?style=flat-square">
  <a href="#本地部署"><img alt="Windows" src="https://img.shields.io/badge/platform-Windows-1769A6?style=flat-square"></a>
  <a href="LICENSE"><img alt="MIT License" src="https://img.shields.io/badge/license-MIT-527044?style=flat-square"></a>
</p>

<p align="center">
  <a href="#核心功能">核心功能</a> ·
  <a href="#本地部署"><strong>快速开始</strong></a> ·
  <a href="docs/README.md">使用手册</a> ·
  <a href="#常见问题">常见问题</a>
</p>

<picture>
  <source media="(max-width: 600px)" srcset="docs/images/assistant-mobile.png">
  <img src="docs/images/assistant.png" alt="PickBuddy 选购助手的初始界面，包含新对话入口、提问区和偏好记忆开关">
</picture>

**PickBuddy** 是一个可在本地部署的消费决策平台。你可以向助手描述购买需求，也可以从商品详情页发起对话。不同的 Agent 分头查询商品和检索评测。你可以在回答中展开每款商品的到手价，核对自己的优惠券能抵多少，也可以点击引用，回到社区读完整的评测。

首次启动会导入 **24 个大类、273 款商品和 292 篇选购资料**。切换[体验账号](#体验账号)，可以用买家身份选购下单，用商家身份发货，也可以进入平台后台审核商品和社区资料。

> [!NOTE]
> 选购助手需要可用的大模型。商品、报价和评测只从站内获取。助手不会代你下单。商品价格与库存仅供演示，支付、物流和退款均为模拟操作。

## 核心功能

### 选购助手

- **多轮选购** · 按预算、用途、规格和个人偏好筛选商品。如果需求不够明确，助手会先追问。查询过程中可以随时修改条件或停止。
- **跨店核价** · 比较同款商品在不同门店的报价，展开到手价明细，分别查看标价、运费和当前可用的优惠。
- **引用与溯源** · 只想了解选购方法时，可以单独检索知识库。查看推荐时，点击引用即可阅读笔记原文。助手在引用前会核对文章版本和授权状态。
- **方案管理** · 编辑问题、重新研究、切换不同版本的回答，或把满意的结果保存到个人中心，方便之后继续比较。

### 对话与记忆

继续追问时，助手会沿用当前对话里已经确认的条件。开启长期记忆后，新的对话也能参考你保存的偏好。

- 在[助手记忆](docs/shopping.md#管理助手记忆)中查看每条偏好的原始表述，为偏好设置适用品类、使用场景和有效期。
- 碰到互相矛盾的偏好时，助手会暂停使用冲突记录，等你确认后再采用。
- 可以只在本次提问中忽略记忆，也可以关闭自动整理、停用单条记录或永久删除。

### 商城与订单

| 功能 | 可以做什么 |
| --- | --- |
| [商品发现](docs/shopping.md#找商品和比较价格) | 按品类、关键词、价格和库存筛选，合并同款商品，收藏商品或关注门店。 |
| [价格追踪](docs/shopping.md#设置提醒) | 查看站内历史价格，订阅降价、补货、上新和新评测提醒。 |
| [优惠与限时购](docs/orders.md#领券与限时购) | 领取普通券或限量券，参加商品秒杀，查看活动受理记录和最终结果。 |
| [购物车与结算](docs/orders.md#结算示例) | 按门店结算，选择地址与优惠券，提交前核对优惠分摊、运费和实付金额。 |
| [订单与售后](docs/orders.md#订单和退款) | 取消待付款订单、模拟支付、查看物流、确认收货、评价与追评、申请整单退款。 |

### 社区与知识库

用户可以发布关联商品的评测与购物笔记，按品类或关注关系浏览内容，收藏笔记、发表评论或关注作者。通过已完成订单发布的评价会保留购后标识。

**公开发布和授权助手引用是两个独立的选择。** 作者允许收录、平台审核通过后，文章才会进入选购知识库。作者可以撤销授权，同时保留文章在社区中的公开展示。[了解内容授权](docs/shopping.md#发布笔记和授权)

### 商家与平台运营

- **[商家工作台](docs/workspace.md#商家工作台)** · 申请开店、分配店员权限、维护商品和库存、配置促销活动、处理发货与退款，查看门店订单统计。
- **[平台管理](docs/workspace.md#平台管理)** · 审核门店、商品和知识收录申请，管理促销活动，核对发券结果，处理举报与工单，查看助手执行记录。

## 本地部署

### 环境准备

仓库提供 Windows 启动脚本。数据库和消息服务等基础设施在 Docker 中运行，前端构建、Java 服务与 Python 进程使用本机环境。

| 组件 | 环境要求 |
| --- | --- |
| 命令行 | Git、PowerShell 7 |
| 容器 | Docker Desktop，使用 Linux 容器 |
| 选购助手 | Python 3.13、uv |
| 业务服务 | JDK 21、Maven |
| 前端 | Node.js 22.12+、npm |

### 配置模型

从仓库根目录的 [配置模板](.env.example) 创建本地 `.env`，已有配置时直接检查下列变量。系统模型使用兼容 Chat Completions 的 JSON 接口。请勿把密钥写入前端代码或提交到 Git。

| 变量 | 用途 |
| --- | --- |
| `MODEL_BASE_URL` | 推理接口根地址，保留版本路径，省略 `/chat/completions` |
| `MODEL_ID` | 服务已开通的模型或接入点 ID |
| `ARK_API_KEY` | 系统模型的服务密钥 |
| `SUMMARY_MODEL_ID` | 可选的同服务摘要模型，空值沿用系统模型 |
| `PROFILE_MASTER_KEY` | 个人 API 凭据加密密钥，使用 32 字节随机值的 Base64 编码。留空时由启动脚本在 `.runtime/v04/profiles.key` 生成，请妥善备份，保留原密钥 |

登录后在[模型设置](http://127.0.0.1:8027/#me/models)确认系统模型，或配置个人 HTTPS 接口、模型 ID 和 API Key。首次使用前请确认发送范围与费用。只想浏览商城、发帖或体验模拟交易，可以暂不配置推理服务。详见[模型与选购助手](docs/shopping.md#模型设置)。

### 首次启动

启动 Docker Desktop，等待引擎就绪。已在仓库内的用户可以直接运行最后一条命令。

```powershell
git clone https://github.com/Dawnbu/PickBuddy.git
cd PickBuddy
# 按上方说明配置根目录 .env，保留已有配置
./deploy/start.ps1 -Rebuild
```

[启动脚本](deploy/start.ps1)会准备本地配置、启动容器、安装依赖、构建应用并导入演示数据。首次构建需要联网下载镜像和依赖。

终端显示 `PickBuddy http://127.0.0.1:8027/` 后，打开 **[本地商城](http://127.0.0.1:8027/)**。知识索引在后台建立，可以先登录或浏览商品。

### 体验账号

首次启动后，在项目根目录下的 `.runtime/v04/accounts.md` 查看初始密码。也可以在[登录页](http://127.0.0.1:8027/#login)注册新账号。

| 身份 | 用户名 | 本地入口 |
| --- | --- | --- |
| 买家 | `buyer` | [选购助手](http://127.0.0.1:8027/#ask) · [商城](http://127.0.0.1:8027/) · [社区](http://127.0.0.1:8027/#community) |
| 商家 | `merchant` | [商家中心](http://127.0.0.1:8027/#merchant) |
| 平台运营 | `owner` | [平台管理](http://127.0.0.1:8027/#admin) |

首次打开选购助手时，按提示开启站内研究。你可以单独决定是否允许助手自动整理长期偏好。

> [!TIP]
> 同时体验买家和商家时，分别使用普通窗口与隐私窗口，避免共用登录状态。请使用虚构的收货地址，勿分享本地账号文件或 `deploy/.env`。

### 停止与再次启动

在项目根目录执行对应命令。正常停机会保留账号、订单、对话和知识库数据。

| 操作 | PowerShell 命令 |
| --- | --- |
| 停止服务 | `./deploy/stop.ps1` |
| 再次启动 | `./deploy/start.ps1` |
| 更新代码后重新构建 | `./deploy/start.ps1 -Rebuild` |

## 常见问题

<details>
<summary><strong>需要配置大模型 API Key 吗？</strong></summary>

使用系统模型时需要在仓库根目录的 `.env` 配置密钥。也可以在个人中心添加自己的 API，或选择部署者已接入的本机模型。未配置模型时仍能浏览商城，助手会提示先选择可用模型。当前版本不访问外部电商网站，也不获取站外实时价格。

</details>

<details>
<summary><strong>商城可以打开，为什么助手暂时找不到资料？</strong></summary>

先确认已开启站内研究，并已确认本次会话使用的模型。新环境需要等待知识索引建成。在 PowerShell 中检查服务状态，第二条命令返回的 `docs` 表示已完成索引的资料数量。

```powershell
Invoke-RestMethod http://127.0.0.1:8027/api/health
Invoke-RestMethod http://127.0.0.1:8041/health
```

如果只有个别笔记无法被引用，请核对作者授权与平台审核状态。

</details>

<details>
<summary><strong>启动中断或无法访问本地页面，在哪里排查？</strong></summary>

确认 Docker Desktop 正在运行，在项目根目录执行 `docker compose -f deploy/compose.yaml ps -a` 查看容器状态。应用日志位于 `.runtime/v04/`，分别以 `market`、`agent` 和 `jobs` 开头。保留现有的 `deploy/.env` 和 Docker 数据卷，避免丢失本地数据或连接凭据。

</details>

更多操作说明见[用户手册](docs/README.md)。
