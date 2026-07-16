"""两层上下文压缩。

L1 子Agent内压缩：Explorer 大量 grep/read 的探索过程压成结构化结论
   （<LOCATIONS> + <SUMMARY>），不把原始命中行/文件内容塞回主线。
L2 跨阶段交接压缩：阶段间只传结论摘要，失败反馈/补丁 diff 截断到上限，
   防止把下个阶段上下文撑爆。

核心收益：单 Agent 的上下文随探索线性膨胀；多 Agent + 两层压缩让主线上下文
只持有结论，突破单 Agent 上下文窗口瓶颈、降低 token 成本。
"""
from __future__ import annotations

import re

_LOC_BLOCK_RE = re.compile(r"<LOCATIONS>.*?</LOCATIONS>", re.DOTALL)
_SUM_BLOCK_RE = re.compile(r"<SUMMARY>.*?</SUMMARY>", re.DOTALL)
_CHANGES_BLOCK_RE = re.compile(r"<CHANGES>.*?</CHANGES>", re.DOTALL)


def extract_explorer_conclusion(text: str) -> str:
    """L1：从 Explorer 输出只抽 <LOCATIONS>+<SUMMARY> 结论，丢掉探索中间产物。

    Explorer 在独立上下文里大量 grep/read，但只该把「改哪、为什么」的结论交回主线。
    无结构化标签时兜底截断（保前 1500 字符）。
    """
    if not text:
        return ""
    parts = []
    for rx in (_LOC_BLOCK_RE, _SUM_BLOCK_RE):
        m = rx.search(text)
        if m:
            parts.append(m.group(0))
    if parts:
        return "\n".join(parts)
    return text[:1500]


def extract_coder_conclusion(text: str) -> str:
    """L1：从 Coder 输出只抽 <CHANGES> 结论（改了什么），丢弃冗长 RATIONALE 全文。"""
    if not text:
        return ""
    m = _CHANGES_BLOCK_RE.search(text)
    return m.group(0) if m else text[:1500]


def truncate_for_handoff(text: str, cap: int = 4000) -> str:
    """L2：跨阶段交接的结论截断——审查反馈/补丁 diff 等长文本截到上限。

    防止 Reviewer 的长篇审查意见或巨型 diff 把 Coder 下一轮上下文撑爆，
    在「保留关键结论」与「控制上下文规模」间取平衡。
    """
    if not text:
        return ""
    return text if len(text) <= cap else text[:cap] + f"\n...[L2 压缩：截断 {len(text) - cap} 字符]"
