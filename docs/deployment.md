# Linux 单机部署与恢复

本文的 `up` 适用于在服务器上构建源码。使用 [GitHub Actions 自动发布与回滚](cicd.md) 时，首次执行 `init`，后续由流水线切换镜像。已有 `secrets/current` 时，恢复备份、更新密钥或证书等操作请按[流水线恢复步骤](cicd.md#日常发布和恢复)执行。

准备 Linux x86_64、Docker Engine、Compose 插件 2.24.4 或更新版本、Bash、OpenSSL 3 和 gzip。构建需要访问镜像及依赖仓库。云端模型无需本机 GPU。默认生产项目为 `pickbuddy-prod`，和本机项目使用独立数据卷。

> **升级前备份。** V11 会移除旧店铺、实物库存和交易、收货地址、商品追踪、实物评价和旧商品券。保留独立社区文章、外部报价、选购记录和决策套餐。升级旧库前先按原环境做好一致性备份。回退旧版需要同时恢复旧库。

## 2 核 2G 试运行

适合个人演示和小规模试用。保留全部 12 个服务，使用同一批应用镜像、账号、密钥和数据卷。默认配置不受影响。小内存主机建议通过 [CI/CD](cicd.md) 获取预构建镜像，避免在服务器编译。服务器与发布版本的部署文件指纹必须一致。

初次部署先按下文放好管理员文件，执行 `bash deploy/production.sh init 服务器IPv4 端口`，然后在仓库根目录创建标记，再触发发布。

```bash
touch secrets/lowmem
bash deploy/production.sh config -q
```

启动脚本会叠加 [lowmem.yaml](../deploy/lowmem.yaml)。恢复默认配置时移走该标记。两种切换都要重新应用编排，单纯停止和启动旧容器不会改变参数。已采用同版本部署脚本并有成功版本清单的实例，先备份，再在维护窗口执行 `bash deploy/production.sh release < secrets/current`。源码构建环境重新执行 `up`。切换期间数据库等容器会重建，保留数据卷。标记随备份保存，镜像回退不会自动撤销标记。

| 项目 | 默认配置 | 小内存配置与代价 |
| --- | --- | --- |
| Java 后端 | 最大堆 512 MiB，Hikari 上限 24 | 最大堆 224 MiB，连接上限 10，初始化重试窗口 30 秒，突发请求更容易排队 |
| Canal | 镜像启动脚本默认最大堆 3 GiB | 最大堆 192 MiB，突发写入时需关注消费延迟 |
| MySQL | 缓冲池 128 MiB，最多 90 个连接 | 缓冲池 48 MiB，最多 32 个连接，缩小日志缓冲、表缓存与诊断历史，可能增加磁盘读取 |
| PostgreSQL | 镜像默认配置 | 共享缓冲 32 MiB，最多 32 个连接，较大排序更容易使用临时文件 |
| Milvus 和 etcd | 默认 Go 内存策略 | Go 运行时软目标分别为 128、48 MiB，未限制向量库的全部原生内存 |

两个 Java 进程均使用串行垃圾回收和一级分层编译，以较小的内存占用换取更低的高负载余量。保持原有的消息确认、数据库持久化、Redis AOF、索引与检索方式。配置没有硬性限制整机内存。Milvus 2.6 的[官方单机内存要求](https://milvus.io/docs/v2.6.x/prerequisite-docker.md)为 8G，2G 属于低于官方要求的试验环境。应观察系统可用内存、交换量、容器重启、队列积压与检索延迟，避免在这台机器上批量建索引或做高并发压测。

旧版部署如果在 Canal 日志中遇到 `too long 'report-password'`，请在维护窗口备份后同步轮换 MySQL 复制账号 `canal` 和 `secrets/services.env` 的 `PB_CDC`，使用 `openssl rand -hex 16` 生成的随机值。重新应用编排并核查缓存失效事件。新安装会自动使用兼容的长度。初始化脚本不会重置已有密码。

## 固定管理账号

将已有的 `secrets/admins.json` 通过受保护的渠道传入服务器仓库的相同位置。全新部署复用这一份文件，用户名和初始密码就保持一致。文件只存用户名与 Argon2id 密码哈希。不要把账号文件、私有配置或密码提交到 Git。

如果是独立新安装且没有初始化文件，可在可信电脑的项目根目录执行 `uv run --project pickbuddy-agent --frozen python deploy/admins.py`，按提示分别设置两组不同的用户名和密码，另行保管明文。脚本拒绝覆盖已有文件。

首次引导在事务中创建 SUPER_ADMIN 和 ADMIN 各一个，用户名冲突时拒绝覆盖。重复启动不会还原旧密码、重新授予已撤销的权限或更改其他账号。已初始化的库请通过个人设置改密。

## 启动与访问

安全组仅向需要的来源开放 Web 端口，SSH 限制管理来源。建议先只允许自己的 IP。普通账号注册赠送 3 次，支持模拟增购，模型和商品检索可能产生真实费用。

进入服务器仓库根目录，将示例 IPv4 替换为服务器实际地址。首次默认端口为 8443，也可指定 443 或其他可用端口。后续省略端口时沿用保存的值。

```bash
bash deploy/production.sh up 203.0.113.10 8443
bash deploy/production.sh ps
```

脚本创建服务凭据、加密主密钥、服务商配置模板和 IP 证书，构建三个应用镜像并启动 12 个容器。只有 Web 映射端口。指定 `127.0.0.1` 时仅监听回环地址。切换到公网时显式指定 `PB_LISTEN=0.0.0.0` 并更换证书。

访问 `https://203.0.113.10:8443/#admin`。使用 443 时可以省略端口。自签名证书有效期 365 天，浏览器默认不信任。先从可信的服务器终端核对证书 SHA-256 指纹，在受管设备中信任公钥证书 `secrets/tls/server.crt` 或换用受信任的 IP 证书。不要分发 `server.key`。未验证证书前请勿输入密码或密钥。

```bash
openssl x509 -in secrets/tls/server.crt -noout -fingerprint -sha256 -dates
curl --cacert secrets/tls/server.crt https://203.0.113.10:8443/api/health
```

更换 IP 或续期时，先将旧证书和私钥备份并移出 `secrets/tls/`，保留目录。重新执行 `up`，再执行 `bash deploy/production.sh exec -T web nginx -s reload`，重新核验证书。当前由容器内的 Nginx 直接终止 HTTPS。

## 配置和升级

- 两类管理员通过[服务商密钥](workspace.md#服务商密钥)编辑 `secrets/providers/.env`。配置 `MODEL_ID`、`ARK_API_KEY` 和京东 `JUSTONEAPI_TOKEN`。可选摘要模型 `SUMMARY_MODEL_ID` 和专业资料 `TAVILY_API_KEY`。所有管理员都能查看文件明文。
- `secrets/services.env` 仅在主机维护。默认模型地址为火山方舟，需切换时修改 `MODEL_BASE_URL` 并重新执行 `up`。先核对新地址并更换配套凭据。保留原 `PROFILE_MASTER_KEY`，否则历史个人 API Key 无法解密。已有卷需配回原服务凭据。
- 升级时保留 `secrets/` 和数据卷。先备份，再更新代码，重复执行 `up`。检查首页、登录、额度和社区。用 `bash deploy/production.sh logs --tail 60 server agent worker` 排查问题，避免公开完整配置、请求内容或日志。
- `bash deploy/production.sh stop` 停止服务，`bash deploy/production.sh start` 启动已有容器。不要删除原数据卷。

## 停机备份和恢复

在维护窗口执行。备份暂停整套服务，归档六个持久卷及 `secrets/`，完成后重新启动原先运行的服务。目标目录需有足够空间且仅管理员可访问。归档含业务数据和密钥，请使用加密存储并保留异机副本。

```bash
bash deploy/snapshot.sh backup /protected/pickbuddy-20261229.tgz
bash deploy/production.sh ps
```

仅将自己信任的备份恢复到匹配代码及镜像版本的新安装。目标不能已有 `secrets/` 或同项目数据卷。IP 变更时先换证书。启动后核对管理员、额度、文章、消息与索引。

```bash
bash deploy/snapshot.sh restore /protected/pickbuddy-20261229.tgz
bash deploy/production.sh up 203.0.113.10 8443
```
