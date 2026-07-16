"""失败归因四类：从 ExecutionTrace 规则推断失败根因（不重跑 task）。

四类（+ OK / UNKNOWN）：
- CONTEXT_LOST  上下文丢失：trace 命中 context length exceeded / token 超预算 / 熔断
- LOCATE_FAIL   定位失败：Explorer 返回文件 ∩ gold 改动文件 = ∅（需 gold_patch）
- PATCH_WRONG   补丁错误：定位命中但 resolved=False，或补丁为空
- TEST_FLAKY    测试 flaky：PASS_TO_PASS 不稳定（需 grade 报告，缺则不下此判）
- OK            成功（resolved=True）
- UNKNOWN       证据不足

用法：
  python -m eval.classify_fail [traces_dir]
现有 trace 多为成功实例（psf__requests-1142），跑子集 + Docker 判分后得到真实四类分布。
"""
from __future__ import annotations

import glob
import json
import os
import re
import sys
from collections import Counter

from core.config import TRACES_DIR

# 从自然语言文本里抽 .py 文件路径（Explorer 的 <LOCATIONS> 输出 / SUMMARY）
_LOC_RE = re.compile(r"([A-Za-z0-9_./\-]+\.py)(?::\d+)?")
# 上下文丢失的信号（error / note / 熔断原因里命中其一即判）
_CTX_LOST_HINTS = ("context length exceeded", "maximum context", "context window",
                   "token limit", "token_budget_exceeded", "contextlength",
                   "max_tokens", "deadline_exceeded")


def _files_from_text(s: str) -> set[str]:
    return {m.strip() for m in _LOC_RE.findall(s or "")}


def _files_from_diff(diff: str) -> set[str]:
    """从 git diff 的 'diff --git a/x b/x' 行提取改动文件（取 b 侧）。"""
    out = set()
    for ln in (diff or "").splitlines():
        if ln.startswith("diff --git"):
            parts = ln.split()
            if len(parts) >= 4:
                out.add(parts[-1].lstrip("b/"))
    return out


def classify_trace(path: str, gold_patch: str | None = None) -> dict:
    """对单条 trace JSON 做失败归因。gold_patch 可选（用于判定位失败）。"""
    with open(path, encoding="utf-8") as f:
        tr = json.load(f)

    steps = tr.get("steps", [])
    explore_out = next((s.get("output", "") for s in steps
                        if s.get("stage") == "explore" and s.get("output")), "")
    located = _files_from_text(explore_out)
    final_patch = tr.get("final_patch", "") or ""
    blob = json.dumps(tr, ensure_ascii=False).lower()

    # 1) 上下文丢失：任何 error/note/熔断命中
    context_lost = any(h.lower() in blob for h in _CTX_LOST_HINTS)

    # 2) 定位失败：定位文件 ∩ gold 文件 = ∅（需 gold_patch 才能判）
    gold_files = _files_from_diff(gold_patch) if gold_patch else None
    locate_fail = bool(gold_files is not None and located
                       and not (located & gold_files))

    resolved = tr.get("resolved")

    # 优先级：上下文丢失（系统性）> 成功 > 定位失败 > 补丁错误 > 未知
    if context_lost:
        cat = "CONTEXT_LOST"
    elif resolved is True:
        cat = "OK"
    elif locate_fail:
        cat = "LOCATE_FAIL"
    elif resolved is False:
        cat = "PATCH_WRONG"
    elif not final_patch.strip():
        cat = "PATCH_WRONG"
    else:
        cat = "UNKNOWN"

    return {
        "trace": os.path.basename(path),
        "instance_id": tr.get("instance_id"),
        "resolved": resolved,
        "category": cat,
        "located_files": sorted(located)[:8],
        "gold_files": sorted(gold_files)[:8] if gold_files else None,
        "final_patch_chars": len(final_patch),
    }


def main(traces_dir: str = TRACES_DIR) -> list[dict]:
    paths = sorted(glob.glob(os.path.join(traces_dir, "*.json")))
    rows = []
    for p in paths:
        try:
            rows.append(classify_trace(p))
        except Exception as e:  # noqa: BLE001
            rows.append({"trace": os.path.basename(p), "category": "PARSE_ERROR",
                         "error": str(e)})

    dist = Counter(r["category"] for r in rows)
    print(f"归因 {len(rows)} 条 trace（目录 {traces_dir}）：")
    for cat, n in dist.most_common():
        print(f"  {cat:<14} {n}")
    print("\n明细：")
    for r in rows:
        print(f"  {r['trace'][:58]:<58} -> {r['category']}")
    return rows


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else TRACES_DIR)
