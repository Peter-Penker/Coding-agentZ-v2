"""MCP 工具服务端（纯 Python，无需 Node）。

通过 MCP 统一接入文件系统、检索与命令行工具：
- 同一套工具实现（与 repo_tools.py 一致）以 MCP 协议再次暴露。
- Explorer Subagent 可通过 MCPServerStdio 连接本服务（USE_MCP=1 开启），
  从而真正走 MCP 协议调用，而非仅 function_tool。

运行方式：
    REPO_PATH=/path/to/repo python -m tools.mcp_servers   # 作为 stdio 子进程被 Agent 拉起
"""
from __future__ import annotations

import os

# 复用 repo_tools 的纯函数实现，避免重复造轮子（同一套语义、两种协议）
from tools import _repo_ops as ops


def build_server(repo_path: str):
    """构造一个 FastMCP server，工具实现绑定到 repo_path。"""
    from mcp.server.fastmcp import FastMCP

    mcp = FastMCP("subagent-repo-tools")

    @mcp.tool()
    def list_dir(path: str = ".") -> str:
        """列出仓库内某目录的一层内容。"""
        return ops.list_dir(repo_path, path)

    @mcp.tool()
    def read_file(path: str, max_lines: int = 0) -> str:
        """读取仓库内某个文本文件。"""
        return ops.read_file(repo_path, path, max_lines)

    @mcp.tool()
    def grep(pattern: str, glob: str = "*.py") -> str:
        """按正则搜索仓库代码。"""
        return ops.grep(repo_path, pattern, glob)

    @mcp.tool()
    def write_file(path: str, content: str) -> str:
        """写入/覆盖仓库内文件（仅新建文件用）。"""
        return ops.write_file(repo_path, path, content)

    @mcp.tool()
    def str_replace(path: str, old_str: str, new_str: str) -> str:
        """精确替换文件中唯一出现的 old_str 为 new_str（修改既有文件首选）。"""
        return ops.str_replace(repo_path, path, old_str, new_str)

    @mcp.tool()
    def run_tests(test_path: str = "") -> str:
        """运行 pytest（本地，仅供参考）。"""
        return ops.run_tests(repo_path, test_path)

    return mcp


def make_mcp_server_for_agent(repo_path: str):
    """给 openai-agents Agent 用的 MCPServerStdio：以子进程方式拉起本模块。

    返回的 server 需在 Runner 之前 await server.connect()。
    """
    from agents.mcp import MCPServerStdio

    env = dict(os.environ)
    env["REPO_PATH"] = os.path.abspath(repo_path)
    return MCPServerStdio(
        params={
            "command": "python",
            "args": ["-m", "tools.mcp_servers"],
            "env": env,
        },
        cache_tool_list=True,
    )


def main() -> None:
    repo_path = os.environ.get("REPO_PATH", "")
    if not repo_path:
        raise SystemExit("REPO_PATH env required")
    build_server(repo_path).run()


if __name__ == "__main__":
    main()
