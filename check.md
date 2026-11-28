# 第六章部署验收记录

首次部署和保留卷重建都通过了验收。两轮分别在 2026-11-28 18:33 和 18:37（香港时间）完成。本机使用 Docker Desktop Linux 引擎，LiteLLM 1.111.0 调用 DeepSeek 官方模型 `deepseek-flash`。[首次输出](evidence/first.json) · [重建输出](evidence/rebuilt.json)

| 宿主机探针 | 首次 / 重建 | 响应摘要 |
|---|---|---|
| 4000 /health/liveliness | 200 / 200 | "I'm alive!" |
| 8080 /health | 200 / 200 | {"status":"ok"} |
| 9090 /-/healthy | 200 / 200 | Prometheus Server is Healthy. |
| 8765 /api/health | 200 / 200 | database 为 ok，版本 12.3.0 |

原始 JSON 中的 200 是旧脚本在读到响应后填入的。提交前已改为读取实际 HTTP 状态码，复查四个地址都返回 200。

两轮中，四个容器都显示 `healthy`。Prometheus 的三个目标 `gateway:4000/metrics`、`agent:8080/metrics`、`localhost:9090/metrics` 都显示 UP。登录 Grafana 后，看板自动加载，四个面板都能查到数据。

每轮先直连网关，确认回答非空、网关和 Agent 的指标可读。网关指标使用网关密钥读取。记下计数后，只用租户 `demo` 向 Agent 发一次请求：“用一句话说明什么是幂等。”

| 证据 | 首次启动 | 保留卷重建后 |
|---|---|---|
| run_id | 50712cbb-b4b2-47c8-938a-30a3d9f909f3 | 20834711-7f04-4d93-be62-05f9d9a7abf0 |
| Agent 终态 | completed | completed |
| Agent 回答 | 幂等是指同一操作执行一次与执行多次所产生的结果或系统状态影响相同。 | 幂等是指同一个操作执行一次与执行多次所产生的效果相同。 |
| 网关请求总数 | 1 → 2 | 1 → 2 |
| Agent 运行总数 | 无样本 → 1 | 无样本 → 1 |
| 网关 Token 总量 | 201 | 207 |
| Agent 平均耗时 | 959 ms | 1.19 s |

![首次运行看板](evidence/first.png)

![重建复验看板](evidence/rebuilt.png)

## 重建与基线

`docker compose down` 保留了两个数据卷。第一次重建后，Prometheus 的查询仍包含旧进程的样本，脚本等到超时也无法确认计数增长。

`verify.py` 改用 20 秒查询窗口。等网关和 Agent 都有新样本、旧样本移出窗口后，再记下起始计数。随后执行 `docker compose up -d --build`，加上 `--wait` 等待四项服务恢复健康。看板自动恢复，上表右栏记录了这次复验结果。

## 脱敏检查

- 逐容器核对实际注入结果。厂商密钥只出现在 gateway，网关密钥以环境变量注入 gateway 和 agent；Prometheus 通过只读 secret 读取网关凭据。
- Agent 镜像配置及构建历史均未出现本次使用的三个凭据值。构建上下文约 64.6 kB，.dockerignore 仅放行三份依赖与源码文件。镜像内 /app 包含 package.json、package-lock.json、server.mjs 和构建时安装的 node_modules。
- 检查实际运行用户 UID 为 1000，Node 为 24.22.3。Dockerfile 的 USER node 实现非 root 运行。网关与 Node 基础镜像已按本次实测 digest 固定。
- 本地 .env 仅用于运行，提交包排除了该文件、宿主机 node_modules 和 Python 缓存。
