# coding-agentZ

一个面向真实开源仓库 issue 修复的协作式 coding agent。核心是用「主控 + 专职子智能体」
的分工替代单 agent 独自完成全流程：定位、实现、审查、验证分别交给上下文隔离的子节点，
主线只承接结论，从而缓解长任务下上下文膨胀和目标漂移的问题。在 SWE-bench Verified 上
与单 agent 基线做控制变量对比。

## 架构

```
              ┌──────────── Orchestrator（主线，只汇总结论）────────────┐
              │                                                        │
 issue ──▶  Explorer ─定位结论─▶  Coder ─补丁─▶  Reviewer ─通过？──────┤
            （只读工具）            （编辑工具）    （纯推理审查）        │
                                                       │ 不通过则回退 Coder │
                                                       ▼                   │
                                                    Tester ─ resolved? ───┘
                                                    （运行测试）
```

每个子节点由 `Runner` 独立运行、各自维护上下文，只把结构化结论交回编排层。Explorer 在
自己的上下文里 grep/read 做定位，主线不会被这些中间产物撑大。

- **Explorer**：定位相关文件与位置，只读工具，回传 `<LOCATIONS>` / `<SUMMARY>`
- **Coder**：按定位结论用 `str_replace` 做最小修改，回传 `<CHANGES>`
- **Reviewer**：不看实现过程，纯推理审查 diff，给 `VERDICT: PASS / REJECT`
- **Tester**：独立运行 FAIL_TO_PASS 测试，判定是否 resolved；失败时解析调用栈反馈 Coder

编排与容错在 `core/handoff.py`：审查闭环有重试上限，瞬态错误退避重试，token / 时间超限
触发熔断降级并输出当前最优补丁。

## 目录结构

```
core/        编排、配置、可靠性、可观测、压缩、记忆、调用栈归因、trace
roles/       Orchestrator + 四个 Subagent 的装配
tools/       代码库工具（function_tool 与 MCP 两种协议包装同一套实现）
eval/        数据集、子集筛选、单/多 agent 评测、Docker 判分、失败归因、路由消融
baselines/   CrewAI 早期原型（迁移前对照，非默认路径）
monitoring/  Prometheus 抓取配置 + Grafana dashboard
run_one.py   端到端跑一条实例
```

## 快速开始

```bash
python -m venv .venv && .venv/Scripts/activate          # Windows
pip install -r requirements.txt
pip install tiktoken opentelemetry-sdk prometheus_client   # 可观测 / token 实测

cp .env.example .env    # 填模型 key / base_url / model（任意 OpenAI 兼容接口）

# 跑一条，产出补丁与 trace（跳过 Docker 判分）
HF_HUB_OFFLINE=1 PYTHONUTF8=1 python run_one.py --repo psf/requests --idx 0 --no-grade
```

首次运行会克隆被测仓库到 `repos/`（按实例的 `base_commit` checkout）；模型调用走 `.env`
配置的接口。

## 配置

`.env` 关键项（完整见 `.env.example`）：

- `DEEPSEEK_API_KEY` / `DEEPSEEK_BASE_URL` / `DEEPSEEK_MODEL`：模型接入（OpenAI 兼容）
- `MODEL_LIGHT` / `MODEL_STRONG`：多模型路由的轻 / 强模型，默认相同（控制变量基线）；做路由消融时设成不同模型
- `MAX_TASK_TOKENS` / `MAX_TASK_SECONDS` / `CIRCUIT_FAIL_THRESHOLD`：单任务预算与熔断阈值
- `MAX_REVIEW_RETRIES` / `MAX_TEST_RETRIES`：审查与测试反馈的重试上限

## 评测

```bash
# 单 Agent vs 多 Agent：同模型 / 同子集 / 同判分，唯一变量是架构
python -m eval.run_eval --repo psf/requests --idx 0

# 工具描述 token：按角色裁剪前后对比
python -m eval.measure_tool_tokens

# 多模型路由消融（A 全强模型 vs B 角色级路由）
python -m eval.eval_routing --subset 5 --repo psf/requests

# 在已有 trace 上跑失败归因四类分布
python -m eval.classify_fail
```

权威判分用 SWE-bench harness（补丁使 FAIL_TO_PASS 全部通过且 PASS_TO_PASS 不退化）。
`eval/grade.py` 在 Linux 直接执行，Windows 经 WSL2。本地 pytest 常因 Python 版本与旧仓库
不兼容而跑不通——这也是 SWE-bench 必须用 Docker 还原指定环境的原因——故 Tester 的本地
判定仅供参考。

## 可观测

`core/observability.py` 给每个子节点阶段打 OpenTelemetry span（agent / stage / token /
延迟 / 成本，parent-child 串联），并暴露 Prometheus 指标（token、累计成本、阶段延迟、
工具调用与失败）。设 `PROMETHEUS_PORT=9100` 跑任务即自动起 `/metrics`，配合 `monitoring/`
里的 prometheus 配置与 Grafana dashboard 可看在线监控；`core/trace.py` 另把每次运行落盘
为 JSON（落盘前做 key / 凭据脱敏），供离线回溯。

## 依赖

Python 3.11，主要依赖 `openai-agents`、`openai`、`datasets`、`pytest`；可选 `tiktoken`、
`opentelemetry-sdk`、`prometheus_client`、`mcp`、`crewai`（后两者分别用于 MCP 服务端与
CrewAI 原型，非默认运行路径）。
