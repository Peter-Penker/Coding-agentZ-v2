# 可观测监控栈（OpenTelemetry → Prometheus → Grafana）

记录分布式链路并导出 Prometheus / Grafana，追踪 token、延迟与工具调用。

`core/observability.py` 在每个 Subagent 阶段记录：
- **OTel span**（分布式链路，parent-child：Orchestrator 为 root，Subagent 为 child），
  属性含 agent / stage / attempt / model / tokens / cost / duration；
- **Prometheus 指标**：

  | 指标 | 类型 | 标签 | 含义 |
  |---|---|---|---|
  | `agentz_tokens_total` | Counter | kind(input/output) | token 用量 |
  | `agentz_cost_usd_total` | Counter | — | 累计成本(USD 估算) |
  | `agentz_stage_latency_seconds` | Histogram | stage | 各阶段延迟 |
  | `agentz_tool_calls_total` | Counter | agent,tool | 工具调用次数 |
  | `agentz_tool_failures_total` | Counter | agent,tool | 工具调用失败次数 |

## 三步起监控

```bash
# 1) 跑 agent 时暴露 /metrics（设 PROMETHEUS_PORT 自动启动 prometheus HTTP server）
PROMETHEUS_PORT=9100 python run_one.py --repo psf/requests --idx 0 --no-grade
# 验证：curl http://localhost:9100/metrics  应看到 agentz_* 指标

# 2) 起 Prometheus 抓取（用本目录配置）
docker run -d --name prom -p 9090:9090 \
  -v "$PWD/monitoring/prometheus.yml:/etc/prometheus/prometheus.yml" \
  prom/prometheus
# 访问 http://localhost:9090，Targets 里 coding-agentz 应 UP

# 3) 起 Grafana，接 Prometheus 数据源，导入 Dashboard
docker run -d --name grafana -p 3000:3000 grafana/grafana
# 访问 http://localhost:3000 (admin/admin)
#   Data Sources → Add Prometheus → URL http://host.docker.internal:9090
#   Dashboards → Import → 上传 monitoring/grafana_dashboard.json
```

## 说明

- **OTel/Prometheus 为可选依赖**：缺失则降级为 no-op（只计时，不导出），不阻塞主流程。
  已装则 `.venv` 里 `opentelemetry-sdk` + `prometheus_client` 直接生效。
- **成本为按模型单价的估算**（USD），在 `core/observability.py:_PRICE_PER_M` 校准；
  token 与延迟为各阶段 trace 实测累加，是监控的核心 SLI。
- 离线回溯另见 `core/trace.py` 的 `ExecutionTrace`（落盘 JSON，落盘前已 PII 脱敏），
  与在线 Prometheus 形成「在线监控 + 离线回溯」双层可观测。
