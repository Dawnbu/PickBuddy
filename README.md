# PickBuddy

PickBuddy 是一个用多 Agent 协作帮你选商品的开源助手。你说出预算、用途和偏好，它会查找候选商品，对照具体型号的使用反馈和专业资料，给出推荐理由、取舍和购买前还需要核实的事项。

[快速开始](#快速开始) · [系统架构](docs/design/architecture.md) · [文档索引](docs/README.md) · [MIT 许可证](LICENSE)

## 一次选购是怎么完成的

> 想买一副 100 元以内的无线蓝牙耳机，最好是入耳式。平时听歌、看电影，比较看重音质和音量。

| 角色 | 在这次选购中做什么 |
| --- | --- |
| Coordinator Agent | 区分预算上限和佩戴偏好，拆分任务。汇总证据后，决定是否需要针对某个型号补查。 |
| Product Agent | 生成搜索词，按价格、型号和佩戴方式筛选商品，保留店铺和商品链接。 |
| Research Agent | 查找同款听感、音量和影音延迟的实测或使用反馈，标明缺少证据的地方。 |

例如，如果某款耳机只有商家宣传的“大音量”，却没有对应型号的实测，推荐中会提示这个缺口。商品卡会标明价格来源，实际价格以结算页为准。

## 工程设计

- **工具管理**　Agent 通过 `search_products` 和 `search_reviews` 获取资料。[ToolManager](buddy/shopping/sources/manager.py) 根据授权和可用性选择渠道，处理重复查询和失败降级。
- **执行与追踪**　[Agent Runtime](buddy/agent/runtime.py) 管理任务派发、工具权限和每个角色的调用次数，记录运行轨迹与模型 Token 用量。
- **评测与回归**　支持 [Agent 端到端评测](docs/specs/v0.3.3/design.md)和[失败案例回归](docs/specs/v0.3.5/design.md)。本地知识库另有 [RAG 评测报告](docs/records/evaluations/gold80-final.md)。

## 快速开始

以下命令在项目根目录的 PowerShell 中执行。建议使用 Python 3.13、uv、Node.js 24、npm 和 Docker Compose。

**1. 准备本地配置**

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

在 `.env` 中设置数据库密码 `PG_PASSWORD` 和模型密钥 `ARK_API_KEY`。默认使用火山方舟，请确认 `MODEL_ID` 对应账号可用且支持 JSON 输出的模型。使用其他兼容服务时同步调整 `MODEL_BASE_URL`、模型名和密钥。请勿提交 `.env`。

**2. 启动数据库、构建前端并运行服务**

```powershell
uv sync --locked --python 3.13
docker compose up -d --wait
uv run --locked alembic upgrade head
npm ci --prefix web
npm run build --prefix web
uv run --locked python -m buddy.main
```

打开 [http://127.0.0.1:8027](http://127.0.0.1:8027/)，注册账号并确认云端处理授权，即可尝试上面的选购问题。

**联网与费用**　默认联网选购，外部来源不可用时不会自动查询本地样例库。京东、小红书等渠道的可用性取决于账号授权和平台限制。模型与第三方搜索可能产生费用。配置可选数据源、启用本地模式或运行 Milvus 时，请查看[部署说明](docs/records/deployment.md)和[当前验证范围](docs/specs/v0.3.7/tasks.md)。
