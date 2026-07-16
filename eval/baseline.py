"""单 Agent baseline（对齐 mini-swe-agent）。

一个 Agent + 一套工具 + 一个上下文，自己定位、自己改、自己测。
没有 Subagent 的上下文隔离，也没有对抗审查——这就是要被对比的基线。
与实验组共享相同模型 / 相同子集 / 相同 Docker 判分，保证「唯一变量是架构」。
"""
from __future__ import annotations

import asyncio
import time

from agents import Agent, Runner

from core.config import RunContext, get_model
from core.trace import ExecutionTrace
from tools.repo_tools import git_diff

BASELINE_INSTRUCTIONS = """\
你是单 Agent 代码修复助手（baseline）。你拥有全部工具，在一个上下文里独立完成：
定位 bug → 实现最小修复 → 自行运行测试自检。

请直接动手：
1. grep / read_file 定位问题；
2. write_file 落地修复；
3. run_tests 自检（如有相关测试）。

要求改动最小、不引入副作用。完成后用一句话总结你改了哪里、为什么。"""


def _build_baseline_agent(ctx: RunContext) -> Agent:
    from tools.repo_tools import make_repo_tools
    return Agent(
        name="BaselineAgent",
        instructions=BASELINE_INSTRUCTIONS,
        model=get_model(),
        tools=make_repo_tools(ctx),
    )


async def run_baseline(ctx: RunContext, trace: ExecutionTrace | None = None) -> ExecutionTrace:
    if trace is None:
        trace = ExecutionTrace(instance_id=ctx.instance_id, system="baseline")
    agent = _build_baseline_agent(ctx)
    t0 = time.time()
    prompt = f"Issue:\n{ctx.problem_statement}\n\n请独立修复。"
    step = trace.add(stage="baseline", attempt=1, input=prompt[:2000])
    try:
        result = await Runner.run(agent, prompt, max_turns=20)
        step.output = str(result.final_output)
        step.ok = True
        step.elapsed_s = time.time() - t0
        u = getattr(result, "usage", None)
        if u is not None:
            step.usage = {"input": getattr(u, "input_tokens", None),
                          "output": getattr(u, "output_tokens", None)}
    except Exception as e:  # noqa: BLE001
        step.ok = False
        step.elapsed_s = time.time() - t0
        step.error = repr(e)
    trace.final_patch = git_diff(ctx.repo_path)
    trace.resolved = None  # 由 Docker 判分决定
    return trace


def run_baseline_sync(ctx: RunContext) -> ExecutionTrace:
    return asyncio.run(run_baseline(ctx))
