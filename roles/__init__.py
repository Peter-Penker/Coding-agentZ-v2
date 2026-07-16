"""Subagent 定义。

一主四从：
  Orchestrator / Explorer / Coder / Reviewer / Tester

每个 Subagent 都是独立的 Agent 实例，由 Runner 分配独立上下文（上下文隔离）。
工具通过 make_repo_tools(ctx) 绑定到「本次任务的代码库」。
"""
# 注：本目录命名为 roles/ 而非 agents/，避免与 openai-agents SDK 的顶层
# `agents` 包同名遮蔽（SDK 由 `import agents` 引入）。
from roles.explorer import build_explorer
from roles.coder import build_coder
from roles.reviewer import build_reviewer
from roles.tester import build_tester
from roles.orchestrator import build_orchestrator, build_all_agents

__all__ = [
    "build_explorer", "build_coder", "build_reviewer",
    "build_tester", "build_orchestrator", "build_all_agents",
]
