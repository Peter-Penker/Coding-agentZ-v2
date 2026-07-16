"""实测：阶段感知工具裁剪的工具描述 token 节省。

对比「全量工具描述」与各 Subagent 裁剪后子集的 token，量化的「工具描述
token 占用降低约 85%」。

口径：把每个 function_tool 序列化成 LLM 实际收到的 OpenAI tools 字段
（type + function.{name,description,parameters} 的 JSON），用 tiktoken 数该
JSON 的 token 数——这就是每次推理被注入的「工具描述 token」。

用法：.venv/Scripts/python.exe eval/measure_tool_tokens.py
"""
from __future__ import annotations

import json

from core.config import RunContext
from tools.repo_tools import TOOL_GROUPS, make_repo_tools

try:
    import tiktoken
except ImportError:
    raise SystemExit("缺少 tiktoken，请在 .venv 里 pip install tiktoken")


def tool_to_openai_schema(t) -> dict:
    """把 function_tool 对象转成 LLM 侧的 tools 字段元素。"""
    return {
        "type": "function",
        "function": {
            "name": t.name,
            "description": t.description or "",
            "parameters": getattr(t, "params_json_schema", {"type": "object"}),
        },
    }


def count_tokens(tools, enc) -> int:
    payload = [tool_to_openai_schema(t) for t in tools]
    return len(enc.encode(json.dumps(payload, ensure_ascii=False)))


def main() -> None:
    ctx = RunContext(repo_path=".")
    enc = tiktoken.get_encoding("cl100k_base")

    full = make_repo_tools(ctx)  # 全量基线
    full_n = count_tokens(full, enc)

    print(f"基线：全量工具（{len(full)} 个）= {full_n} tokens\n")
    print(f"{'分组':<10}{'工具数':<8}{'tokens':<10}{'降幅'}")
    print("-" * 52)
    for group in ("readonly", "edit", "test"):
        tools = make_repo_tools(ctx, group=group)
        n = count_tokens(tools, enc)
        cut = (full_n - n) / full_n * 100 if full_n else 0.0
        names = ",".join(TOOL_GROUPS[group])
        print(f"{group:<10}{len(tools):<8}{n:<10}{cut:5.1f}%   [{names}]")

    # Explorer(readonly) 的降幅 = 的主要来源
    ro = make_repo_tools(ctx, group="readonly")
    ro_cut = (full_n - count_tokens(ro, enc)) / full_n * 100 if full_n else 0.0
    print(f"\n→ Explorer 只读组相比全量降幅：{ro_cut:.1f}%（「工具描述 token↓」实测值）")


if __name__ == "__main__":
    main()
