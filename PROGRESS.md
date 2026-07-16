# 开发笔记

记录各模块的实现状态与本机复现方式。各项性能数字（token、延迟、成本、解决率）随
模型、子集、运行环境变化较大，需在目标环境自行实测，本文不预设。

## 模块实现状态

| 模块 | 位置 | 说明 |
|---|---|---|
| 主 + 四从编排 | `roles/` + `core/handoff.py` | Explorer/Coder/Reviewer/Tester，各 Subagent 独立上下文，只把结论回传主线 |
| 单 Agent 基线 | `eval/baseline.py` | 对照组：同模型、同工具、单上下文，独立定位/改/测 |
| CrewAI 早期原型 | `baselines/crewai_proto.py` | 迁移到 Agents SDK 前的对等协作原型，保留作对照（非默认路径） |
| 工具按角色裁剪 | `tools/repo_tools.py` (`TOOL_GROUPS`) | Explorer 只读 / Coder 编辑 / Tester 测试，最小权限 |
| 两层上下文压缩 | `core/compress.py` | Explorer 结论抽取 + 跨阶段交接截断 |
| 多模型路由 | `core/config.py` + `eval/eval_routing.py` | 任务级与角色级两种策略；消融脚本固定架构对比模型选择 |
| 可靠性 | `core/reliability.py` | 瞬态错误退避重试 + token 硬预算 + 全链路 deadline + 熔断降级 |
| 安全 | `tools/_repo_ops.py` + `handoff._untrusted` | 路径越界拦截 / 敏感路径黑名单 / 命令非 shell / prompt 注入隔离 / trace 落盘脱敏 |
| 调用栈归因 | `core/callstack.py` | 测试失败 traceback 结构化，反馈 Coder 定向重试 |
| 可观测 | `core/observability.py` + `monitoring/` | OpenTelemetry 分布式 span + Prometheus 指标 + Grafana 面板 |
| 失败归因 | `eval/classify_fail.py` | 在 trace 上规则推断：定位失败 / 补丁错误 / 测试 flaky / 上下文丢失 |
| 三层记忆 | `core/memory.py` | 工作记忆 (`RunContext`) / 短期 (handoff 结论) / 长期 (repo 级 JSON，跨实例复用) |
| Docker 判分 | `eval/grade.py` | SWE-bench harness，Windows 下经 WSL2 执行 |

## 本机环境

- Python 3.11；依赖见 `requirements.txt`，另装 `tiktoken`、`opentelemetry-sdk`、`prometheus_client`（后两者缺失时可观测降级为 no-op，不阻塞主流程）
- 模型走 OpenAI 兼容接口，在 `.env` 配 `DEEPSEEK_API_KEY` / `DEEPSEEK_BASE_URL` / `DEEPSEEK_MODEL`（变量名沿用历史命名，可指向任意兼容网关）
- 数据集 SWE-bench Verified：首次从 HuggingFace 下载，后续 `HF_HUB_OFFLINE=1` 走本地缓存
- 判分：swebench harness 仅支持 Linux（依赖 `resource` 模块），Windows 下经 WSL2 执行，需在 WSL2 内备好 docker 与 swebench

## 复现命令

```bash
PY=path/to/python   # 指向装好依赖的解释器

# 端到端跑一条，产出补丁与 trace（跳过 Docker 判分）
HF_HUB_OFFLINE=1 PYTHONUTF8=1 $PY run_one.py --repo psf/requests --idx 0 --no-grade

# 单 Agent vs 多 Agent 对比（需 Docker 判分环境）
$PY -m eval.run_eval --repo psf/requests --idx 0

# 工具描述 token：裁剪前后对比
$PY -m eval.measure_tool_tokens

# 失败归因：在已有 trace 上跑分类
$PY -m eval.classify_fail

# 多模型路由消融：A 全强模型 vs B 角色级路由（需在 .env 配不同的 MODEL_LIGHT / MODEL_STRONG）
$PY -m eval.eval_routing --subset 5 --repo psf/requests

# 起监控：暴露 /metrics 给 Prometheus / Grafana（见 monitoring/README.md）
PROMETHEUS_PORT=9100 $PY run_one.py --repo psf/requests --idx 0 --no-grade
```

Windows 终端建议带 `PYTHONUTF8=1`，避免少量非 GBK 字符触发编码错误。

## 说明

- 本地 pytest 常因 Python 版本与旧仓库不兼容而跑不通（这正是 SWE-bench 必须用 Docker 还原指定环境的原因）；Tester 的本地判定仅供参考，权威结果以 Docker 判分为准。
- 被测仓库克隆在 `repos/`（体积大，未入库），由 `eval/repos.py` 按实例的 `base_commit` 自动克隆/复位。
