"""Explorer Subagent：代码库定位。

核心价值（上下文隔离）：在独立上下文内大量 grep/read，只把「相关文件路径 + bug
定位」这一结论交回主 Agent，主上下文不被探索的脏活污染。
"""
from __future__ import annotations

from agents import Agent

from core.config import RunContext, get_model
from tools.repo_tools import make_repo_tools

EXPLORER_INSTRUCTIONS = """\
你是代码库定位专家 Explorer。你的工作区是一个真实的代码仓库（通过工具访问）。

任务：根据给定的 issue（bug/需求）描述，定位最可能需要修改的文件与位置。

工作方法（务必高效，**总工具调用不超过 ~8 次**，定位到就立即输出结论）：
1. 先 grep 几个 issue 关键词，锁定候选文件（1-2 次 grep 足够）。
2. read_file 只读最相关的 1-3 个文件的关键片段，确认 bug 位置。
3. **不要遍历整个仓库、不要反复读同一文件、不要返回大段源码。**

输出格式（严格遵守，定位完成后立即按此格式输出，不要再调用工具）：
<LOCATIONS>
- <相对路径>:<行号或函数名> —— 为什么相关
- ...
</LOCATIONS>
<SUMMARY>
用 3-5 句话说明 bug 根因与应修改的方向。
</SUMMARY>

注意：
- 你只负责定位，不要修改任何文件（不要调用 write_file）。
- 你只有 list_dir / read_file / grep 这几个工具，**没有 bash / shell / 运行命令 /
  运行测试 的工具，不要尝试调用它们**，否则会报错。"""


def build_explorer(ctx: RunContext, model=None) -> Agent:
    # 只读工具组（阶段感知裁剪）：list_dir / read_file / grep，物理上无法改库。
    # model 由 build_all_agents 按 角色级路由策略注入；默认 get_model()。
    return Agent(
        name="Explorer",
        instructions=EXPLORER_INSTRUCTIONS,
        model=model or get_model(),
        tools=make_repo_tools(ctx, group="readonly"),
    )
