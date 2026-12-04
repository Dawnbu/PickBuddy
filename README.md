# PickBuddy

**v0.4 · 站内商城、消费决策与社区**

从预算和用途出发，比较不同店铺的商品、规格、运费和个人可用券。用户决定买哪件，完成模拟交易后可评价、追评或申请售后。文章经作者授权、运营审核后才进入选购知识库。默认只用站内数据，不需要外部模型密钥。

[本机部署](docs/records/deployment.md) · [限量券秒杀测试计划](docs/specs/v0.4/seckill-test-plan.md) · [架构](docs/design/architecture.md) · [完整需求](docs/specs/v0.4/prd.md) · [文档索引](docs/README.md) · [MIT 许可证](LICENSE)

## 快速开始

在装有 Docker Desktop、Java 21、Maven、Python 3.13、uv 和 Node.js 的 Windows 机器上，从仓库根目录运行 PowerShell。

```powershell
./deploy/start.ps1 -Rebuild
```

打开[本地商城](http://127.0.0.1:8027/)。首次启动为本机生成 `.runtime/v04/accounts.md`，里面有消费者 `buyer`、商家 `merchant` 和运营 `owner` 的初始登录信息。密码仅保存在本地，勿提交或转发。可自行注册，使用虚构地址。交易、物流、余额变化仅供本机演示，所有标价均为站内样本。

| 体验路径 | 能看到什么 |
| --- | --- |
| [综合商城](http://127.0.0.1:8027/) | 24 个大类，273 款示例商品。可以从[图书](http://127.0.0.1:8027/#home?q=图书)按题材逛，或搜“纯棉短袖 L码”“双人冬被”“卫生纸 140g”。[生活百货样例与原创指南](deploy/assortment.txt)随启动导入 |
| [选购助手](http://127.0.0.1:8027/#ask) | 输入“50 元内适合通勤读的科幻小说”。展开到手价、阅读证据、点进对应规格。输入“只看知识，耳机怎么试戴”可单查资料 |
| [我的记忆](http://127.0.0.1:8027/#me/memory) | 在对话中说“记住我喜欢科幻小说”，待后台保存后另开会话问“推荐一本图书”。可查原话、改适用范围、停用或删除。自动整理需另外开启。见[多层记忆设计](docs/specs/v0.4/design.md#商城-memory-agent-接入) |
| [领券](http://127.0.0.1:8027/#offers) → [示例商品](http://127.0.0.1:8027/#item/1) → [购物车](http://127.0.0.1:8027/#cart) | 领取满 600 减 120 的平台券，选择标准装一件。初始商品价 699 元，运费 10 元，使用该券应付 589 元 |
| [订单](http://127.0.0.1:8027/#orders) → [商家](http://127.0.0.1:8027/#merchant/orders) | 用消费者模拟支付，用商家在声屿生活馆发货，再用消费者确认收货、写评价。建议用两个独立浏览器会话 |
| [社区](http://127.0.0.1:8027/#community) → [我的文章](http://127.0.0.1:8027/#me/posts) → [知识审核](http://127.0.0.1:8027/#admin/knowledge) | 发布文章并授权，运营审核后可被检索。撤回后按内容版本即时拒绝引用 |
| [运营概览](http://127.0.0.1:8027/#admin) | 查看缓存计数、Canal 连接、消息投递与异常，侧栏有发券对账、订单相关工单与助手轨迹 |

## 工程设计

- [pickbuddy-web](pickbuddy-web/src/market/) 使用 React、TypeScript 和 Vite。Java 同源提供生产构建，浏览器只需要访问一个入口。
- [pickbuddy-server](pickbuddy-server/) 使用 Spring Boot、MySQL、Redis、Memcached、Caffeine、Canal 和 RabbitMQ。交易、身份、社区、审核、价格和优惠都归 Java。
- [pickbuddy-agent](pickbuddy-agent/market/) 复用 [Agent Runtime](pickbuddy-agent/buddy/agent/runtime.py)。FastAPI 负责 AI 管理和在线任务，独立 [Worker](pickbuddy-agent/market/worker.py) 负责授权、索引、撤回及评测。PostgreSQL 保存 AI 状态，Milvus 提供向量召回。
- [deploy](deploy/) 提供本地基础设施、数据、迁移和验收脚本。`./deploy/stop.ps1` 停机保留卷，`./deploy/start.ps1` 再启动。只有运行专项测试才需要 `-Second`。

历史 v0.3.7 的原始组件和离线评测仍在各工程内。新版入口不运行旧单体，不接入爬虫、第三方商品或内容 API、网页搜索、小红书或 MCP。历史文档中的联网部署步骤不适用于 v0.4。
