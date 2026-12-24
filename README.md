<h1 align="center">PickBuddy</h1>

<p align="center">可本地部署的多 Agent 选购助手与电商社区</p>

<p align="center">
  <a href="#功能概览">功能概览</a> ·
  <a href="#安装与启动">安装与启动</a> ·
  <a href="docs/README.md">使用手册</a>
</p>

![PickBuddy 选购助手初始界面](docs/images/assistant.png)

## 功能概览

- **[智能选购](docs/shopping.md#向助手提问)** · 根据预算、用途和偏好筛选商品，比较跨店到手价，附上可查阅的站内资料。
- **[偏好记忆](docs/shopping.md#管理助手记忆)** · 跨会话保留选购偏好，支持查看来源、修改、删除或在本次对话中忽略。
- **[商城交易](docs/orders.md)** · 支持领券、限时抢购、购物车结算、订单跟踪和售后退款。
- **[社区与知识库](docs/shopping.md#发布笔记和授权)** · 发布评测和购物笔记，参与讨论。文章经作者授权和平台审核后可供助手引用。
- **[商家与运营](docs/workspace.md)** · 管理门店、商品、库存和促销活动，处理订单、内容审核与用户反馈。

## 安装与启动

**Windows 环境** · Git、PowerShell 7、Docker Desktop（Linux 容器）、JDK 21、Maven、Python 3.13、uv 和 Node.js 22.12+。

安装以上工具并启动 Docker Desktop，在 PowerShell 中运行以下命令。

```powershell
git clone https://github.com/Dawnbu/PickBuddy.git
cd PickBuddy
./deploy/start.ps1 -Rebuild
```

首次启动会下载依赖并导入演示数据，无需配置外部模型密钥。支付、发货和退款均为模拟操作。

打开 [http://127.0.0.1:8027](http://127.0.0.1:8027/)，使用本机 `.runtime/v04/accounts.md` 中的体验账号登录。

在项目根目录运行 `./deploy/stop.ps1` 停止服务并保留数据，之后用 `./deploy/start.ps1` 再次启动。
