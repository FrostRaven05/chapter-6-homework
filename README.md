# 第六章 · PI Agent 部署

PI Agent 通过 LiteLLM 调用 DeepSeek。Prometheus 每 15 秒采集网关和 Agent 的指标，Grafana 用这些数据展示请求数、Token 用量和运行耗时。

部署环境用 Docker Desktop 的 Linux 容器引擎和 Compose v2.30+。本机验收版本如下。

| 组件 | 版本 |
|---|---|
| Docker / Compose | 29.9.3 / 5.7.1 |
| LiteLLM / Prometheus / Grafana | 1.111.0 / 3.5.0 / 12.3.0 |
| Node（Alpine 镜像） | 24.22.3 |
| PI Agent Core / PI AI | 均为 0.87.1 |
| prom-client | 15.1.3 |

Agent 的依赖版本锁在 `agent/package-lock.json`。

## 在另一台机器启动

把 `.env.example` 复制为 `.env`，填入 DeepSeek API Key、以 `sk-` 开头的随机网关密钥和 Grafana 管理员密码。宿主机已设置 `DEEPSEEK_API_KEY` 时，可沿用该变量。

在本目录启动四个服务：

```powershell
docker compose up -d --build
docker compose ps
```

等四项都显示 `healthy`，用 `admin` 登录 Grafana，在 Dashboards 打开「PI Agent · 运行验收」。

| 服务 | 宿主机默认入口 | 容器内连接 |
|---|---|---|
| LiteLLM | http://127.0.0.1:4000 | 通过 HTTPS 转发至 DeepSeek |
| PI Agent | http://127.0.0.1:8080 | 请求 http://gateway:4000/v1/chat/completions |
| Prometheus | http://127.0.0.1:9090 | 每 15 秒抓取 gateway:4000、agent:8080、localhost:9090 |
| Grafana | http://127.0.0.1:8765 | 通过 http://prometheus:9090 查询 |

`.env` 中的四个 `*_PORT` 控制宿主机映射。Compose 按表中顺序等待前一项的健康检查通过。Grafana provisioning 在启动时自动加载数据源和看板。首次创建 Grafana 数据卷时应用初始管理员密码。

## 验收

运行 `python verify.py`（Python 3.10+，只用标准库）。脚本先直连网关一次。等 Prometheus 采集到这次调用，再记下网关和 Agent 的计数，只向 Agent 发一次请求。Agent 回答后，脚本最多等 60 秒，检查两个计数是否都增长。

脚本会输出健康检查、抓取状态、Agent 回答、计数变化和四个面板的值。保存输出并截取看板。然后保留数据卷，重建服务：

```powershell
docker compose down
docker compose up -d --build
```

等四项恢复 `healthy`，再运行一次 `python verify.py` 并截图。

本次两轮均通过。每轮 Agent 都返回 `completed` 和非空回答，网关请求数从 1 增至 2，Agent 运行数从无样本变为 1。四个面板都有数据。[两轮记录和截图](check.md)

手动检查接口可用以下命令：

```powershell
curl.exe -fsS http://127.0.0.1:4000/health/liveliness
curl.exe -fsS http://127.0.0.1:8080/health
curl.exe -fsS http://127.0.0.1:9090/-/healthy
curl.exe -fsS http://127.0.0.1:8765/api/health
Invoke-RestMethod http://127.0.0.1:8080/v1/runs -Method Post -ContentType 'application/json; charset=utf-8' -Body '{"input":"用一句话说明什么是幂等","tenant":"demo"}'
```

最后一行会多发一次模型请求。请在自动验收前或结束后执行，以免影响计数。每个请求单独创建 PI 会话，同步返回 `run_id/status/output`。模型请求超过 90 秒会中止。

| 看板 | PromQL |
|---|---|
| 网关请求数 | `sum(litellm_proxy_total_requests_metric_total)` |
| 网关 Token 用量 | `sum(litellm_total_tokens_metric_total)` |
| Agent 运行数 | `sum(agent_runs_total)`，原始序列含 status、tenant |
| Agent 平均耗时 | `sum(agent_run_duration_ms_sum) / sum(agent_run_duration_ms_count)`，毫秒 |

## 凭据与构建

只构建 Agent 镜像。`agent/.dockerignore` 只允许依赖清单、锁文件和源码进入构建上下文。`agent/Dockerfile` 先执行 `npm ci`，再复制源码。只改源码时可以复用依赖层。容器以非 root 用户 `node` 运行。

Git 忽略项目根目录的 `.env`。只有 gateway 使用厂商密钥。Agent 使用网关密钥，Prometheus 从只读文件读取同一密钥。Grafana 单独设置管理员密码。
