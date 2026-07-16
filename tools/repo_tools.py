"""代码库工具集（OpenAI function-calling 协议）。

设计要点：
1. 所有工具通过 make_repo_tools(ctx) 工厂生成，闭包捕获 RunContext，
   把工具调用范围锁定在「本次任务的代码库」内，避免越权。
2. 用 openai-agents 的 @function_tool 装饰器，即 SDK 原生的 OpenAI 协议工具调用，
   非「自己手搓」——DeepSeek 端识别为标准 tools 字段。
3. 语义全部委托给 tools/_repo_ops.py，同一套实现还被 mcp_servers.py 以 MCP
   协议再次暴露（通过 MCP 统一接入文件系统、检索与命令行工具）。
"""
from __future__ import annotations

from typing import Callable

from agents import function_tool

from core.config import RunContext
from tools import _repo_ops as ops
from tools._repo_ops import git_diff, reset_repo  # 导出供 core/handoff.py 使用


# 阶段感知工具分组：各 Subagent 只挂本职所需工具子集，
# 既符合最小权限，又削减每次推理注入的「工具描述 token」。
# readonly=Explorer / edit=Coder / test=Tester / full=全量基线；Reviewer 无工具。
TOOL_GROUPS: dict[str, list[str]] = {
    "readonly": ["list_dir", "read_file", "grep"],
    "edit":     ["list_dir", "read_file", "grep", "write_file", "str_replace"],
    "test":     ["run_tests", "read_file"],
    "full":     ["list_dir", "read_file", "grep", "write_file", "str_replace", "run_tests"],
}


def make_repo_tools(ctx: RunContext, group: str | None = None) -> list[Callable]:
    """为一次任务构造一组 function_tool，绑定到 ctx.repo_path。

    group=None（或 "full"）返回全量；传 "readonly"/"edit"/"test" 则按阶段感知
    裁剪——Explorer 只读、Coder 编辑、Tester 测试，物理上限制各 Subagent 只能做
    本职操作，同时降低每次推理注入的工具描述 token（实测见 eval/measure_tool_tokens.py）。
    """

    @function_tool
    def list_dir(path: str = ".") -> str:
        """列出仓库内某目录的一层内容（文件/子目录）。path 为相对仓库的路径。"""
        return ops.list_dir(ctx.repo_path, path)

    @function_tool
    def read_file(path: str, max_lines: int = 0) -> str:
        """读取仓库内某个文本文件。max_lines=0 表示读取全部（受上限保护）。"""
        return ops.read_file(ctx.repo_path, path, max_lines)

    @function_tool
    def grep(pattern: str, glob: str = "*.py") -> str:
        """在仓库内按正则 pattern 搜索代码（默认只搜 *.py）。返回命中文件:行:内容。"""
        return ops.grep(ctx.repo_path, pattern, glob)

    @function_tool
    def write_file(path: str, content: str) -> str:
        """【仅用于新建文件】用 content 整体写入仓库内某文件。
        修改既有文件请用 str_replace，禁止用本工具重写整个既有文件（会丢失内容）。"""
        return ops.write_file(ctx.repo_path, path, content)

    @function_tool
    def str_replace(path: str, old_str: str, new_str: str) -> str:
        """【修改既有文件首选】在文件中找到唯一出现的 old_str，替换为 new_str。
        old_str 必须与文件内容精确匹配且唯一；不唯一/未找到都会报错。
        优点：只改必要片段，不重写整文件，产出最小补丁。"""
        return ops.str_replace(ctx.repo_path, path, old_str, new_str)

    @function_tool
    def run_tests(test_path: str = "") -> str:
        """在仓库内运行 pytest（可指定测试文件/节点）。返回截断后的输出。
        注意：本地环境依赖可能与 SWE-bench 官方环境不一致，结果仅供参考；
        权威判分以 eval/grade.py 的 Docker 沙盒为准。
        """
        return ops.run_tests(ctx.repo_path, test_path)

    all_tools = [list_dir, read_file, grep, write_file, str_replace, run_tests]
    if group is None or group == "full":
        return all_tools
    allowed = set(TOOL_GROUPS.get(group, TOOL_GROUPS["full"]))
    return [t for t in all_tools if t.name in allowed]
