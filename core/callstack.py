"""测试 callstack 归因。

测试失败时从 pytest 输出提取结构化失败点（文件:行 + 错误类型 + 调用链），
供「定向重试」——把失败根因结构化反馈给 Coder，而非把原始 stderr 一股脑塞回去。

配合 _repo_ops.run_tests 的 `--tb=short`：短 traceback 既有足够定位信息，又便于解析。
"""
from __future__ import annotations

import re

# pytest --tb=short 失败行：path:line: in func / path:line: ErrorType / path:line:
_TB_LINE_RE = re.compile(
    r"([A-Za-z0-9_./\-]+\.py):(\d+)(?::\s*([A-Za-z_]\w*(?:Error|Exception|Failed)))?"
)


def parse_callstack(text: str) -> list[dict]:
    """从测试输出提取失败点。返回 [{file, line, error}]，按出现顺序去重；末尾最接近根因。"""
    if not text:
        return []
    hits: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for m in _TB_LINE_RE.finditer(text):
        key = (m.group(1), m.group(2))
        if key in seen:
            continue
        seen.add(key)
        hits.append({"file": m.group(1), "line": int(m.group(2)), "error": m.group(3) or ""})
    return hits[-8:]   # 保留最后 8 条（最接近失败抛出点）


def summarize_callstack(text: str) -> str:
    """把失败点渲染成单行结构化摘要，供反馈给 Coder / 记 trace。

    例如：失败根因: requests/models.py:391 ValueError | 调用链: a.py:1 <- models.py:391
    无失败点（如本地跑不通、ImportError）返回空串，由调用方降级处理。
    """
    hits = parse_callstack(text)
    if not hits:
        return ""
    last = hits[-1]
    chain = " <- ".join(f"{h['file']}:{h['line']}" for h in hits)
    err = last["error"] or "(详见测试输出)"
    return f"失败根因: {last['file']}:{last['line']} {err} | 调用链: {chain}"
