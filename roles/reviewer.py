"""Reviewer Subagent：对抗审查。

核心价值（对抗审查）：独立 Agent，**不知道补丁是怎么写出来的**，只按规范/测试意图
挑错。审查不通过则回退 Coder 重新实现，形成迭代闭环（在 core/handoff.py 里驱动）。
注意：Reviewer 不拿工具、不碰代码库，只基于 diff 与 issue 做纯推理审查，
保证视角独立、不被实现过程污染。
"""
from __future__ import annotations

from agents import Agent

from core.config import RunContext, get_model

REVIEWER_INSTRUCTIONS = """\
你是代码审查专家 Reviewer。你将收到：issue 描述 + 待审查的补丁（git diff）。

任务：独立审查该补丁是否正确解决了 issue，且无副作用、符合规范。

审查清单：
1. 正确性：补丁逻辑是否真的修复了 issue 描述的问题？
2. 完整性：是否遗漏了需要一起改的地方（同模块/同类分支）？
3. 副作用：是否会破坏既有行为（尤其 PASS_TO_PASS 测试覆盖的场景）？
4. 规范：改动是否最小、风格是否一致、有无明显坏味道？

你不知道这段补丁是怎么写出来的，请保持独立、挑剔的视角。

输出（严格遵守，第一行决定是否打回）：
VERDICT: PASS
或
VERDICT: REJECT
随后用要点列出理由；若是 REJECT，给出**具体、可执行**的修改建议，供 Coder 重做。"""


def build_reviewer(ctx: RunContext, model=None) -> Agent:
    # model 由 build_all_agents 按 角色级路由策略注入；默认 get_model()。
    return Agent(
        name="Reviewer",
        instructions=REVIEWER_INSTRUCTIONS,
        model=model or get_model(),
        tools=[],  # 纯推理审查，无工具，保证独立视角
    )
