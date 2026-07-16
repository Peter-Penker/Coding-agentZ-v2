"""AI 判分（LLM-as-judge）：不用 Docker，用 LLM 判补丁是否正确解决 issue。

为快速复现：本地 pytest 因 Python 3.11 不兼容旧 repo（collections.MutableMapping 等
移除）走不通——这正是 SWE-bench 必须 Docker 的根因（每实例要特定 Python 环境）。
退化为 LLM 判分：LLM 看 issue + model_patch + gold_patch，判 resolved。

局限：非 SWE-bench 标准（标准是 FAIL_TO_PASS/Pass2Pass 的 Docker 判分），有 LLM
主观偏差。需标注「LLM 判分，Docker 标准判分待补」。但消融对比（基础版 vs
完整版）用同一 LLM、同一 prompt 判分，相对差异仍有说服力——唯一变量仍是
「测试失败后的反馈策略」。
"""
from __future__ import annotations

import os
import re

from dotenv import load_dotenv
from openai import OpenAI

load_dotenv()

_JUDGE_PROMPT = """你是 SWE-bench 判分助手。判断「待评补丁」是否正确解决了 issue（与 gold 补丁同根因/等效）。

【issue】
{issue}

【gold 补丁（参考标准）】
{gold}

【待评补丁】
{patch}

判定标准：
- 待评补丁修复了 issue 的根因（与 gold 同一根本问题），且无明显副作用/回归 → RESOLVED: YES
- 否则（没修复 / 修错地方 / 引入副作用 / 空补丁）→ RESOLVED: NO

第一行必须严格是：RESOLVED: YES 或 RESOLVED: NO
随后给 1-2 句理由。
"""


def grade_llm(issue: str, model_patch: str, gold_patch: str,
              model: str | None = None) -> tuple[bool | None, str]:
    """LLM 判分：返回 (resolved, reason)。resolved=None 表示 LLM 未给出明确判定。"""
    if not model_patch or not model_patch.strip():
        return False, "空补丁"
    client = OpenAI(base_url=os.getenv("DEEPSEEK_BASE_URL", ""),
                    api_key=os.getenv("DEEPSEEK_API_KEY", ""))
    model = model or os.getenv("DEEPSEEK_MODEL", "deepseek-chat")
    prompt = _JUDGE_PROMPT.format(issue=(issue or "")[:2000],
                                  gold=(gold_patch or "")[:4000],
                                  patch=model_patch[:4000])
    try:
        r = client.chat.completions.create(
            model=model, messages=[{"role": "user", "content": prompt}],
            max_tokens=200, temperature=0,
        )
    except Exception as e:  # noqa: BLE001
        return None, f"LLM 调用失败: {e}"
    out = r.choices[0].message.content or ""
    m = re.search(r"RESOLVED:\s*(YES|NO)", out, re.IGNORECASE)
    resolved = (m.group(1).upper() == "YES") if m else None
    return resolved, out.strip()


if __name__ == "__main__":
    # 自测：对 psf__requests-1142 的补丁做 AI 判分
    import json
    from eval import subset
    from core.config import RESULTS_DIR

    ds = subset.load_swe_bench()
    inst = subset.pick_one(ds, repo="psf/requests", idx=0)
    with open(f"{RESULTS_DIR}/patch__{inst['instance_id']}.diff", encoding="utf-8") as f:
        patch = f.read()
    resolved, reason = grade_llm(inst["problem_statement"], patch, inst.get("patch", ""))
    print(f">>> AI 判分 {inst['instance_id']}: resolved={resolved}")
    print(reason[:500])
