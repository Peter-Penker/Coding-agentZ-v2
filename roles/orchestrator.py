"""Orchestrator 主 Agent + 全套 Agent 装配。

两种调度方式（README 详述）：
- 自动 Handoff 模式（本文件 build_orchestrator）：Orchestrator 通过 handoffs=[...]
  把 4 个 Subagent 注册为「可转交对象」，由模型在推理时自主决定何时转交。
  忠实于 openai-agents SDK 的 Handoff 机制。
- 编排闭环模式（core/handoff.py run_subagent_pipeline）：程序化地
  定位→实现→审查(打回重做)→测试，带重试上限与超时降级，确定性、可评测。
  评测主循环默认走这条，因为它有界、可复现，且精确对应「审查未通过—回退实现—
  再次验证」的迭代闭环与容错策略。
"""
from __future__ import annotations

from agents import Agent

from roles.explorer import build_explorer
from roles.coder import build_coder
from roles.reviewer import build_reviewer
from roles.tester import build_tester
from core.config import MAX_REVIEW_RETRIES, RunContext, get_model

ORCHESTRATOR_INSTRUCTIONS = f"""\
你是协作式 Coding Agent 的主控 Orchestrator。流程：
1) 转交 Explorer 定位相关代码 → 拿回定位结论；
2) 转交 Coder 生成最小修复补丁 → 拿回补丁；
3) 转交 Reviewer 审查补丁 → 不通过则回退 Coder 重做，最多 {MAX_REVIEW_RETRIES} 次；
4) 转交 Tester 运行测试 → 判定是否 resolved。
你是唯一持有全局上下文的 Agent，只汇总各 Subagent 的结论，不亲自写代码。"""


def build_all_agents(ctx: RunContext, model_policy: str | None = None) -> dict[str, Agent]:
    """构造一主四从，工具均绑定到 ctx.repo_path。

    model_policy（路由消融用；主流程默认 None 保持控制变量）：
    - None / "default"：全用 get_model()（DEEPSEEK_MODEL）——架构主对比的固定单模型基线；
    - "strong"：所有 Subagent 用 MODEL_STRONG（A 臂：全强模型基线）；
    - "role"：角色级路由，按职责配轻/强（B 臂：Coder/Reviewer 强，Explorer/Tester/Orchestrator 轻）。
    eval_routing 按臂注入；run_subagent_pipeline 从 ctx.extra["model_policy"] 透传。
    """
    from core.config import MODEL_STRONG, model_for_role

    def _model(role: str):
        if model_policy == "strong":
            return get_model(MODEL_STRONG)
        if model_policy == "role":
            return get_model(model_for_role(role))
        return get_model()

    return {
        "orchestrator": Agent(
            name="Orchestrator",
            instructions=ORCHESTRATOR_INSTRUCTIONS,
            model=_model("orchestrator"),
            tools=[],
        ),
        "explorer": build_explorer(ctx, _model("explorer")),
        "coder": build_coder(ctx, _model("coder")),
        "reviewer": build_reviewer(ctx, _model("reviewer")),
        "tester": build_tester(ctx, _model("tester")),
    }


def build_orchestrator(ctx: RunContext) -> Agent:
    """自动 Handoff 模式的 Orchestrator（把 4 个 Subagent 注册为 handoff 目标）。"""
    agents = build_all_agents(ctx)
    return Agent(
        name="Orchestrator",
        instructions=ORCHESTRATOR_INSTRUCTIONS,
        model=get_model(),
        tools=[],
        handoffs=[agents["explorer"], agents["coder"], agents["reviewer"], agents["tester"]],
    )
