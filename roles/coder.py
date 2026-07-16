"""Coder Subagent：根据定位结论生成最小修复补丁。

用 str_replace 做外科手术式修改；系统产出的补丁 = 仓库在 Coder 修改后的 git diff。
"""
from __future__ import annotations

from agents import Agent

from core.config import RunContext, get_model
from tools.repo_tools import make_repo_tools

CODER_INSTRUCTIONS = """\
你是补丁实现专家 Coder。你的工作区是一个真实的代码仓库（通过工具访问）。

输入：issue 描述 + Explorer 给出的定位结论（<LOCATIONS> 与 <SUMMARY>）。
任务：实现**最小且正确**的修复。

工作方法（务必最小改动）：
1. 先 read_file 复核 Explorer 指出的位置，**复制确切的目标代码片段**。
2. 用 str_replace(path, old_str, new_str) 做精确替换：old_str 必须是文件中唯一
   出现的原文片段（可带上下文行以保证唯一），new_str 为修改后内容。可多次调用
   str_replace 修改不同位置。
3. 改完可 read_file 自检修改是否正确。

【硬性约束】
- **修改既有文件一律用 str_replace，禁止用 write_file 重写整个既有文件**
  （整文件重写会丢失内容、产生巨型 diff，是严重错误）。
- write_file 仅用于「新建」不存在的文件。
- 不要写测试文件、不要改无关文件、改动越少越好。
- 你只有 list_dir / read_file / grep / write_file / str_replace 这几个工具，
  **没有 bash / shell / 运行测试 / 运行命令 的工具，不要尝试调用它们**；
  完成修改后立即输出结论，不要做多余验证。

完成后输出（严格遵守）：
<CHANGES>
- <相对路径>: 改了什么、为什么
</CHANGES>
<RATIONALE>
简述修复原理。
</RATIONALE>"""


def build_coder(ctx: RunContext, model=None) -> Agent:
    # 编辑工具组（裁剪）：去掉 run_tests——测试验证是 Tester 的独立职责，
    # Coder 自带 run_tests 会破坏「独立判定」原则并徒增工具描述 token。
    # model 由 build_all_agents 按 角色级路由策略注入；默认 get_model()。
    return Agent(
        name="Coder",
        instructions=CODER_INSTRUCTIONS,
        model=model or get_model(),
        tools=make_repo_tools(ctx, group="edit"),
    )
