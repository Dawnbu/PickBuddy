# 用 GitHub Actions 发布 PickBuddy

## 还没有服务器

将项目代码和两个工作流一起推到 GitHub，在 Actions 里查看 **PickBuddy CI/CD**。先用普通分支验证。仓库须启用 Actions，允许工作流使用 GitHub Packages。此时无需域名、服务器密码、管理员账号或模型密钥。保持仓库变量 `PB_DEPLOY_ENABLED` 未设置。

| 操作 | 校验和构建 | 上传 GHCR | 更新服务器 |
| --- | --- | --- | --- |
| 推送普通分支或发起 PR | 是 | 否 | 否 |
| 推送到 `main` | 是 | 是 | 否 |
| 推送 `v*` 标签 | 是 | 是 | 开启部署后执行 |
| 在 `main` 手动选 `deploy` | 是 | 是 | 开启部署后执行 |
| 在 `main` 手动选 `rollback` | 跳过 | 否 | 开启部署后回到上一版 |

[入口工作流](../.github/workflows/ci.yml)控制触发条件与权限。[构建工作流](../.github/workflows/build.yml)在临时 Linux 机器运行 [ci.sh](../deploy/ci.sh)，执行 Python 离线测试，构建三个镜像，用临时凭据和数据卷启动 12 个容器，校验 HTTPS，再跑连接 MySQL、Redis 的 Java 测试和浏览器测试。流水线还校验小内存编排语法，并检查活动变更是否经过 Canal 到达缓存失效消费者。浏览器覆盖新用户 3 次、模拟支付后 23 次、重复通知不重复到账。不调用付费选购。测试结束销毁临时卷。只在一次性工作目录中运行该脚本。

通过后直接发布已测镜像，用完整提交 SHA 标记。`ghcr.io/dawnbu/pickbuddy-web`、`pickbuddy-server`、`pickbuddy-agent` 分别对应前端、Java 和 Python，Worker 共用 Python 镜像。Actions 摘要中的 `Release` 记录提交、部署文件指纹、三个镜像摘要。重跑同一提交可能覆盖同名标签，实际部署固定使用本次镜像摘要。保留当前和上一个版本对应的镜像。若已有同名包，需允许本仓库写入。[GitHub 镜像仓库说明](https://docs.github.com/en/packages/working-with-a-github-packages-registry/working-with-the-container-registry)

## 有服务器后只需配置一次

1. 准备 [Linux 部署要求](deployment.md)中的环境，另需 curl、OpenSSH 和 Git。以专用部署用户在 `/opt/pickbuddy` 放置本仓库对应版本，确保该用户可以操作 Docker。服务器需能访问 GHCR 和基础镜像仓库。私有包可在服务器上用只具备所需包读取权限的账号和 `read:packages` 经典令牌执行 `docker login ghcr.io -u 账号`，在密码提示时输入令牌。凭据留在部署用户的 Docker 配置中。
2. 按[固定管理账号](deployment.md#固定管理账号)上传原 `secrets/admins.json`。在服务器上初始化，示例 IP 和 HTTPS 端口按实际替换。首次走流水线时执行 `init` 即可。已有生产实例接入前先备份，确认仓库和数据库在同一版本，第一次切换没有自动回退目标。

```bash
cd /opt/pickbuddy
bash deploy/production.sh init 203.0.113.10 8443
bash deploy/fingerprint.sh
```

3. 低内存主机可先按[试运行说明](deployment.md#2-核-2g-试运行)放置标记。给流水线单独生成一对 SSH 密钥。将公钥按下列格式作为部署用户 `~/.ssh/authorized_keys` 中的独立一行，替换示例公钥。这把钥匙只执行接收版本的命令。保留独立的运维登录方式。确保运行器能访问 SSH 端口，应用端口按实际访问来源放行。

```text
restrict,command="cd /opt/pickbuddy && bash deploy/production.sh release" ssh-ed25519 替换为公钥内容 pickbuddy-actions
```

4. 在 GitHub 仓库 **Settings → Environments** 创建 `production`，限制可部署分支为 `main` 和标签 `v*`，限制创建版本标签的权限。可按需设置发布审批。在该环境添加以下 Secrets。不要把 SSH 私钥、服务商密钥或管理账号写进代码。[GitHub 环境与部署保护](https://docs.github.com/en/actions/how-tos/deploy/configure-and-manage-deployments/control-deployments)

| 环境 Secret | 填写内容 |
| --- | --- |
| `PB_HOST` | 公网 IPv4，不带协议或端口 |
| `PB_SSH_PORT` | SSH 端口，省略时为 22，和网站端口独立 |
| `PB_USER` | 部署用户名 |
| `PB_SSH_KEY` | 专用 SSH 私钥完整多行文本，用于非交互登录 |
| `PB_KNOWN_HOSTS` | 在可信服务器控制台读取 `/etc/ssh/ssh_host_ed25519_key.pub`，将 IP 放在公钥类型和公钥内容之前，如 `203.0.113.10 ssh-ed25519 公钥内容`。非默认端口写 `[203.0.113.10]:2222 ssh-ed25519 公钥内容` |

5. 在 **Settings → Secrets and variables → Actions → Variables** 创建**仓库变量** `PB_DEPLOY_ENABLED=true`。首次在 **Actions → PickBuddy CI/CD → Run workflow** 选 `main` 和 `deploy`。查看 `production` 任务是否成功，在服务器运行 `bash deploy/production.sh ps`，按[启动与访问](deployment.md#启动与访问)核验 IP 证书、登录和额度。在后台配置服务商文件。日常部署不会覆盖该文件或重置账号。

## 日常发布和恢复

只给审核通过的主干提交打新版本标签。确认当前 HEAD 就是验证过的主干提交，且示例标签尚未使用。启用部署后以下操作会更新生产环境。

```bash
git tag v5.2.1 HEAD
git push origin v5.2.1
```

同一时间只允许一次生产切换。先拉取三个指定摘要，再执行 Compose 更新，等待容器就绪，最后从服务器通过 IP 证书请求 `/api/health`。单机切换可能短暂中断，不检测公网安全组是否可达。拉取失败时保留现有服务。切换后检查失败时尝试恢复最近一次成功版本，任务仍标记失败。若首次上线失败、强制中断或恢复失败，立即检查 `ps` 和 `logs`。若异常断开留下 `secrets/release.lock` 空目录，确认没有发布进程后才可移除该空目录。

- **手动回退** 在 `main` 选择 `rollback`，或在服务器执行 `echo rollback | bash deploy/production.sh release`。仅在已有上一版时可用。`secrets/current` 与 `secrets/previous` 保存成功版本清单。回退不会恢复数据库、账号或密钥。
- **恢复备份、更新证书或服务配置** 使用匹配版本和原有密钥。必要时先运行 `init`，再用 `bash deploy/production.sh release < secrets/current` 重新应用当前镜像。更换证书后重新加载 Nginx。
- **编排或数据库变化** [指纹脚本](../deploy/fingerprint.sh)覆盖生产编排与发布脚本、MySQL 迁移和 Python 的建表模块。指纹不一致时会在切换前停止。它不能判断全部业务兼容性。关闭自动部署，按[备份与恢复](deployment.md#停机备份和恢复)备份，先在独立环境演练升级。维护窗口内更新服务器仓库到目标版本，将旧 `current` 和 `previous` 移出 `secrets/` 单独归档，核对目标指纹后按首次部署执行。升级失败需按原版本和备份恢复，勿直接降库。
