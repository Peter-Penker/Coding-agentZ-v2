"""可观测：OpenTelemetry 分布式 span + Prometheus 指标。

- 每个 Subagent 的 Runner.run 包一层 OTel span，记 agent/stage/attempt/(tokens,
  延迟, 成本)；span 自动 parent-child（Orchestrator 为 root，Subagent 为 child）。
- Prometheus Counter/Histogram：阶段延迟、token 用量、累计成本、工具调用/失败。
- 配合 core/trace.py 的 ExecutionTrace（落盘 JSON，离线回溯）形成「在线监控 +
  离线回溯」双层可观测。

OTel/Prometheus 为可选依赖：缺失则降级为 no-op（只计时，不导出），不阻塞主流程。
成本为按模型单价的估算（USD），可在 _PRICE_PER_M 校准。
"""
from __future__ import annotations

import os
import time
from contextlib import contextmanager

try:
    from opentelemetry import trace
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor, ConsoleSpanExporter
    _HAS_OTEL = True
except ImportError:
    _HAS_OTEL = False

try:
    from prometheus_client import Counter, Histogram, start_http_server
    _HAS_PROM = True
except ImportError:
    _HAS_PROM = False


# ---------- 成本估算（USD / 1M tokens，按模型单价；可校准）----------
# 默认按 deepseek-chat 单价粗估；实际成本请按所用模型单价在 _PRICE_PER_M 校准。
_PRICE_PER_M = {"deepseek-chat": (0.14, 0.28)}
_DEFAULT_PRICE = (0.5, 1.5)


def estimate_cost_usd(model: str, input_tokens: int, output_tokens: int) -> float:
    pin, pout = _PRICE_PER_M.get(model, _DEFAULT_PRICE)
    return input_tokens / 1_000_000 * pin + output_tokens / 1_000_000 * pout


# ---------- Prometheus 指标（模块级单例）----------
if _HAS_PROM:
    TOOL_CALLS = Counter("agentz_tool_calls_total", "工具调用次数", ["agent", "tool"])
    TOOL_FAILS = Counter("agentz_tool_failures_total", "工具调用失败次数", ["agent", "tool"])
    STAGE_LATENCY = Histogram("agentz_stage_latency_seconds", "阶段延迟(秒)", ["stage"])
    TOKEN_USAGE = Counter("agentz_tokens_total", "token 用量", ["kind"])
    TASK_COST = Counter("agentz_cost_usd_total", "任务累计成本(USD)")
else:
    TOOL_CALLS = TOOL_FAILS = STAGE_LATENCY = TOKEN_USAGE = TASK_COST = None


_tracer = None
_prom_started = False


# Prometheus metrics HTTP server 端口：设 PROMETHEUS_PORT 环境变量（如 9100）则在跑 task
# 时自动暴露 /metrics，供 Prometheus 抓取 / Grafana 面板消费；默认 0 = 不启动（评测并行友好）。
PROM_METRICS_PORT = int(os.environ.get("PROMETHEUS_PORT", "0"))


def init_observability(service_name: str = "coding-agentz-v2",
                       prom_port: int | None = None):
    """初始化 OTel tracer（Console span 导出）+ 可选 Prometheus HTTP server。幂等。

    prom_port 传 None 时取 PROM_METRICS_PORT（即 PROMETHEUS_PORT 环境变量）；设
    PROMETHEUS_PORT=9100 即在跑 task 时自动暴露 /metrics 供 Grafana 消费（见 monitoring/）。
    """
    global _tracer, _prom_started
    if _tracer is not None:
        return _tracer
    if _HAS_OTEL:
        provider = TracerProvider(resource=Resource.create({"service.name": service_name}))
        provider.add_span_processor(BatchSpanProcessor(ConsoleSpanExporter()))
        trace.set_tracer_provider(provider)
        _tracer = trace.get_tracer(service_name)
    effective_port = prom_port if prom_port is not None else PROM_METRICS_PORT
    if _HAS_PROM and not _prom_started and effective_port:
        try:
            start_http_server(effective_port)
            _prom_started = True
        except OSError:
            pass  # 端口被占则跳过（评测并行时常见）
    return _tracer


@contextmanager
def stage_span(stage: str, agent_name: str = "", attempt: int = 0, model: str = ""):
    """包一个阶段的 OTel span + Prometheus 延迟直方图。无 OTel 时退化为纯计时。"""
    t0 = time.monotonic()
    span = None
    if _HAS_OTEL and _tracer is not None:
        span = _tracer.start_as_current_span(f"stage.{stage}")
        span.__enter__()
        span.set_attribute("agent", agent_name)
        span.set_attribute("stage", stage)
        span.set_attribute("attempt", attempt)
        span.set_attribute("model", model)
    try:
        yield span
    finally:
        elapsed = time.monotonic() - t0
        if span is not None:
            span.set_attribute("duration_s", elapsed)
            span.__exit__(None, None, None)
        if _HAS_PROM:
            STAGE_LATENCY.labels(stage=stage).observe(elapsed)


def record_usage(model: str, input_tokens: int | None, output_tokens: int | None,
                 span=None) -> float:
    """把 token 用量记进 span attribute + Prometheus，返回估算成本(USD)。"""
    inp = int(input_tokens or 0)
    out = int(output_tokens or 0)
    cost = estimate_cost_usd(model, inp, out)
    if span is not None and _HAS_OTEL:
        span.set_attribute("tokens.input", inp)
        span.set_attribute("tokens.output", out)
        span.set_attribute("cost.usd", cost)
    if _HAS_PROM:
        TOKEN_USAGE.labels(kind="input").inc(inp)
        TOKEN_USAGE.labels(kind="output").inc(out)
        TASK_COST.inc(cost)
    return cost
