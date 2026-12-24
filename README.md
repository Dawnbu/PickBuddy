<h1 align="center">PickBuddy</h1>

<p align="center">
  <strong>多 Agent 选购助手与电商社区</strong><br>
  从一句购买需求出发，比较到手价，核对推荐依据，再决定要不要买。
</p>

<p align="center">
  <a href="#快速开始">快速开始</a> ·
  <a href="docs/README.md">用户手册</a> ·
  <a href="#系统架构">系统架构</a> ·
  <a href="#限量券压测">限量券压测</a> ·
  <a href="#参与贡献">参与贡献</a>
</p>

![PickBuddy 选购助手比较《流浪地球》和《三体》的含运费价格，并引用站内读书笔记解释通勤阅读的取舍](docs/images/assistant.png)

**《三体》便宜 3 元，为什么先推荐《流浪地球》？** 如果每天在地铁上只能读十几分钟，短篇集更容易读完一个故事。要是喜欢追一条连续的线索，便宜一点的《三体》第一部反而更合适。

在 PickBuddy 里，点击引用就能读到推荐所依据的原文，展开「到手价明细」就能核对标价、运费和自己能用的券。**助手通过只读工具查询商城，下单和支付由你确认。**

> v0.4 是可在本机运行的演示项目。默认使用站内规则和检索，无需外部模型密钥。商品、价格和社区内容来自站内样本，不抓取外站数据。支付、发货和退款均为模拟操作。

## 快速开始

在 Windows 上准备 **PowerShell 7、Docker Desktop（Linux 容器）、JDK 21、Maven、Python 3.13、uv 和 Node.js 22.12+**。先启动 Docker Desktop，首次构建需要联网下载依赖和镜像。

```powershell
git clone https://github.com/Dawnbu/PickBuddy.git
cd PickBuddy
./deploy/start.ps1 -Rebuild
```

终端显示商城地址后，打开 [PickBuddy](http://127.0.0.1:8027/)。初始密码见本机 `.runtime/v04/accounts.md`，请勿分享该文件或 `deploy/.env`。

1. 用 `buyer` 登录[选购助手](http://127.0.0.1:8027/#ask)，开启站内研究，输入「50 元内适合通勤读的科幻小说」。首次启动时，知识索引可能还在准备。
2. 展开「到手价明细」，点击回答中的文章标题核对原文。想只看资料，可以另开对话问「只看知识，耳机怎么试戴」。
3. 想走完交易流程，按[结算示例](docs/orders.md#结算示例)领券并模拟支付。在另一个隐私窗口用 `merchant` 发货，再切回买家确认收货。请使用虚构地址。

运行 `./deploy/stop.ps1` 停机并保留数据，下次用 `./deploy/start.ps1` 启动。遇到问题可以先看[常见问题](docs/README.md#常见问题)。

## 还可以试什么

| 场景 | 操作 |
| --- | --- |
| [跨会话记忆](docs/shopping.md#管理助手记忆) | 告诉助手「记住我喜欢科幻小说」。保存后另开对话问「推荐一本图书」，再勾选「本次忽略偏好记忆」比较回答。 |
| [跨店比价](docs/shopping.md#找商品和比较价格) | 在 24 个大类、273 款示例商品中按规格筛选。打开「同款不同店」，核对不同门店的含运费报价，留意单册和套装的区别。 |
| [社区与知识库](docs/shopping.md#发布笔记和授权) | 发布笔记并授权，用 `owner` 审核收录。撤回授权后，助手再次检索时会排除这篇笔记。 |
| [限量券与秒杀](docs/orders.md#领券与限时购) | 参加限量活动，凭受理号查看结果。领券成功后去券包核对，商品抢购成功后去订单页模拟支付。 |
| [商家与运营](docs/workspace.md) | 商家管理库存、配置促销和处理售后。运营人员可以核查发券记录、查看异常消息和助手执行轨迹。 |

## 系统架构

浏览器只访问 Spring Boot。Java 服务负责身份、库存、价格与交易，Python 服务负责选购研究和记忆。后台 Worker 与 Agent 共用 Python 工程，独立运行。

```mermaid
flowchart TB
    Web["React · TypeScript"] -->|HTTP / SSE| Java["Spring Boot · 业务 API"]
    Java --> Data["MySQL · Redis · Memcached"]
    Java <-->|任务与事件| MQ["RabbitMQ"]
    MQ <--> Agent["FastAPI · 在线 Agent"]
    MQ <--> Worker["Python Worker · 索引与记忆"]
    Agent -->|只读工具| Java
    Agent --> AI["PostgreSQL · Milvus"]
    Worker --> AI
```

### 一次选购请求

1. **理解需求。** [选购助手](pickbuddy-web/src/market/chat.tsx)提交问题。[Agent Runtime](pickbuddy-agent/buddy/agent/runtime.py) 根据[选购策略](pickbuddy-agent/market/research.py)分派商品查询和资料检索任务。需求不明确时先向用户追问。
2. **核价与查证。** 商品任务查询在售规格、门店报价和优惠。[资料检索](pickbuddy-agent/market/search.py)用 RRF 合并 BM25 和 Milvus 的召回结果，引用前再次核对授权和文章版本。向量检索不可用时退回 BM25。
3. **生成方案。** 回答附带报价和来源，用户可以追问、编辑需求或保存方案。[偏好记忆](pickbuddy-agent/market/memory.py)可以限定适用品类和场景，后台整理工作由 [Worker](pickbuddy-agent/market/worker.py) 执行。

### 一次限量券请求

[领券接口](pickbuddy-server/src/main/java/cn/pickbuddy/Claims.java)用 Redis Lua 在一次原子操作中检查重复请求、预扣库存并写入 Redis Stream。接口返回受理号后，Java 服务把领取意图和待发送事件写入同一个 MySQL 事务，再通过 [RabbitMQ](pickbuddy-server/src/main/java/cn/pickbuddy/Messaging.java) 异步发券。用户可以凭受理号查询最终结果。

## 限量券压测

本机单个 Java 实例，JMeter 100 线程，1 秒启动。每轮 10,000 个用户各领一次，库存 10,000 张。三种实现轮换执行，表中各项取三轮中位数。

| 实现 | 接口 QPS | 平均耗时 | P95 | P99 |
| --- | ---: | ---: | ---: | ---: |
| MySQL 同步发券 | 156.90 | 613.61 ms | 1,236 ms | 1,726 ms |
| Redis Lua 预扣，同步发券 | 137.94 | 708.50 ms | 1,301 ms | 1,610 ms |
| Redis Lua 预扣，RabbitMQ 异步发券 | **2,668.80** | **32.51 ms** | **60 ms** | **101 ms** |

库存充足时，增加预扣步骤后仍同步发券，接口反而更慢。改成异步受理后，**接口 QPS 达到 MySQL 同步方案的约 17 倍**。同步接口返回时已发券，异步接口返回时只完成了预扣。这个倍数只衡量接口受理能力，最终发券结果另行对账。

[JMeter 测试计划](deploy/checks/seckill.jmx) · [对照实验脚本](deploy/checks/seckill.py) · [同步预扣对照组](pickbuddy-server/src/test/java/cn/pickbuddy/SynchronousReservation.java) · [指标复算](deploy/checks/seckill_review.py)

## 参与贡献

从 `main` 创建开发分支，提交 Pull Request 时说明改动、验证步骤和结果。界面改动请附截图，涉及用户操作的改动请同步更新[用户手册](docs/README.md)。请勿提交本地配置、账号或运行数据。

下面的检查可在仓库根目录执行，无需启动数据库或模型服务。

```powershell
uv sync --project pickbuddy-agent --frozen
./pickbuddy-agent/.venv/Scripts/python.exe -m pytest -q deploy/checks/test_seckill.py pickbuddy-agent/tests/test_market_local.py pickbuddy-agent/tests/test_architecture.py
```

## 许可证

[MIT](LICENSE) © 2026 Dawnbu
