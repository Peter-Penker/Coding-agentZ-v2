"""Tester Subagent：运行测试、独立判定是否 resolved。

核心价值（独立判定）：不让 Coder 自证通过；Tester 独立运行 FAIL_TO_PASS 测试，
给出 pass/fail 与失败原因。本地运行仅供参考，权威判分见 eval/grade.py（Docker）。
"""
from __future__ import annotations

from agents import Agent

from core.config import RunContext, get_model
from tools.repo_tools import make_repo_tools

TESTER_INSTRUCTIONS = """\
你是测试验证专家 Tester。你的工作区是一个真实的代码仓库（通过工具访问）。

输入：issue 描述 + 必须由「修复后」通过的测试列表（FAIL_TO_PASS）。
任务：运行这些测试，独立判定是否通过。

工作方法（务必果断，**只跑一次测试**就判定）：
1. 用 run_tests 运行给定的测试路径/节点，**只调用一次**。
2. 根据这一次的结果直接判定；**不要反复重试、不要读大量文件、不要试图修复**。
   （本地环境依赖可能与官方不同，若因 ImportError/收集失败而无法运行，如实报告
   "本地无法运行"即可，权威判分以 Docker 沙盒为准。）
3. 立即按格式输出结论。

注意：你只负责运行与判定，不要修改源码。

输出（严格遵守，第一行是判定）：
RESOLVED: YES
或
RESOLVED: NO
随后给出：跑了哪些测试、通过/失败情况、失败根因摘要。"""


def build_tester(ctx: RunContext, model=None) -> Agent:
    # 测试工具组（裁剪）：run_tests + read_file，不能改源码。
    # model 由 build_all_agents 按 角色级路由策略注入；默认 get_model()。
    return Agent(
        name="Tester",
        instructions=TESTER_INSTRUCTIONS,
        model=model or get_model(),
        tools=make_repo_tools(ctx, group="test"),
    )
