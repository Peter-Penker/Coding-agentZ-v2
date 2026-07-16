"""CrewAI 早期原型。

背景：项目早期用 CrewAI 搭过多智能体协作原型，发现其在代码任务里：
- 角色对等协作 → 上下文耦合严重（每个 Agent 都要拿到完整上下文才能干活）；
- 角色间通信开销大（task 结果在 Agent 间反复传递，token 翻倍）；
- 缺乏「主控决定转交」的细粒度控制。
故迁移至 OpenAI Agents SDK 的「主 + 专职 Subagent + Handoff」分层架构。

本文件保留该原型作为对照（非默认运行路径）。如需运行：
    pip install crewai
    python -m baselines.crewai_proto
"""
from __future__ import annotations


CREW_BLUEPRINT = """
# CrewAI 原型设计（与最终架构对照）

from crewai import Agent, Task, Crew

explorer = Agent(
    role="Explorer", goal="定位 issue 相关代码",
    backstory="代码库导航专家", allow_delegation=False, verbose=True,
    # CrewAI 的对等模式下，explorer 也需要持有较完整的任务上下文 → 上下文耦合
)
coder = Agent(
    role="Coder", goal="生成最小修复补丁",
    backstory="资深工程师", allow_delegation=False, verbose=True,
)
reviewer = Agent(
    role="Reviewer", goal="审查补丁",
    backstory="严格的技术评审", allow_delegation=False, verbose=True,
    # CrewAI 中 task 结果以「上下文」逐级传递，链路长时 token 开销显著
)
tester = Agent(
    role="Tester", goal="运行测试判定 resolved",
    backstory="测试工程师", allow_delegation=False, verbose=True,
)

tasks = [
    Task(description="定位 issue: {issue}", agent=explorer, expected_output="相关文件与位置"),
    Task(description="依据定位实现修复", agent=coder, expected_output="补丁"),
    Task(description="审查补丁", agent=reviewer, expected_output="通过/打回+理由"),
    Task(description="运行测试", agent=tester, expected_output="resolved?"),
]
crew = Crew(agents=[explorer, coder, reviewer, tester], tasks=tasks, verbose=True)
# crew.kickoff(inputs={"issue": issue_text})

# 评估结论（迁移动因）：
# - 对等角色 → 每个角色都倾向于拉满上下文 → 上下文耦合，无法做到 Agents SDK 的「隔离探索」；
# - task 串行传递 → 通信/token 开销大，且审查打回的「回退闭环」要自己手搓，CrewAI 不原生支持；
# - 故迁移至 OpenAI Agents SDK：Handoff 原生支持「主控自主转交」+ 独立上下文，更干净。
"""


def show_blueprint() -> str:
    return CREW_BLUEPRINT


if __name__ == "__main__":
    print(CREW_BLUEPRINT)
    print("\n[提示] 这是设计原型与迁移对照说明，CrewAI 为重型依赖，未默认安装。")
