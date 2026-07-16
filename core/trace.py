"""ExecutionTrace：记录多智能体协作全过程，供失败回溯与评测分析用。

每条 trace = 一次任务运行，按阶段（explore/code/review/test）记录输入、输出、
耗时、token、以及 Reviewer 打回的重试历史。最终落盘 JSON 到 traces/。
"""
from __future__ import annotations

import json
import os
import re
import time
import uuid
from dataclasses import asdict, dataclass, field
from typing import Any

from . import config as C


@dataclass
class Step:
    stage: str                       # explore / code / review / test / orchestrator
    attempt: int = 0                 # 第几轮（用于 review 打回的迭代闭环）
    input: str = ""
    output: str = ""
    ok: bool = True
    elapsed_s: float = 0.0
    usage: dict[str, Any] = field(default_factory=dict)
    note: str = ""
    error: str = ""


@dataclass
class ExecutionTrace:
    instance_id: str
    system: str = "subagent"         # subagent | baseline
    steps: list[Step] = field(default_factory=list)
    final_patch: str = ""
    resolved: bool | None = None     # None=未判分
    started_at: float = field(default_factory=time.time)

    def add(self, **kw) -> Step:
        s = Step(**kw)
        self.steps.append(s)
        return s

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def save(self, out_dir: str | None = None) -> str:
        out_dir = out_dir or C.TRACES_DIR
        os.makedirs(out_dir, exist_ok=True)
        tid = self.instance_id or uuid.uuid4().hex[:8]
        path = os.path.join(out_dir, f"{self.system}__{tid}__{int(self.started_at)}.json")
        safe = _redact(self.to_dict())   # 落盘前 PII 脱敏（sk-*/password=/token=…）
        with open(path, "w", encoding="utf-8") as f:
            json.dump(safe, f, ensure_ascii=False, indent=2)
        return path


# 安全：trace 落盘前 PII 脱敏——issue/工具输出里可能夹带 key、
# 凭据，trace 被分享/上传时会造成泄露；落盘前正则替换掉。
_PII_PATTERNS = [
    (re.compile(r"sk-[A-Za-z0-9_\-]{20,}"), "sk-***REDACTED***"),         # OpenAI key
    (re.compile(r"(?i)password\s*=\s*\S+"), "password=***REDACTED***"),
    (re.compile(r"(?i)(api[_-]?key|secret|token)\s*[=:]\s*[A-Za-z0-9_\-]{16,}"),
     r"\1=***REDACTED***"),
    (re.compile(r"AKIA[0-9A-Z]{16}"), "AKIA***REDACTED***"),              # AWS access key
]


def _redact(obj):
    """递归对 dict/list/str 做 PII 脱敏；非字符串原样返回。"""
    if isinstance(obj, str):
        for rx, repl in _PII_PATTERNS:
            obj = rx.sub(repl, obj)
        return obj
    if isinstance(obj, dict):
        return {k: _redact(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_redact(v) for v in obj]
    return obj


def summarize(trace: ExecutionTrace) -> str:
    """人类可读的执行小结（控制台打印 / README 引用）。"""
    lines = [f"[Trace] instance={trace.instance_id} system={trace.system} resolved={trace.resolved}"]
    for s in trace.steps:
        flag = "OK " if s.ok else "ERR"
        lines.append(f"  - {flag} {s.stage}(#{s.attempt}) {s.elapsed_s:.1f}s :: {s.note}")
    return "\n".join(lines)
