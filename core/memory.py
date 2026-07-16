"""三层记忆。

- working（工作记忆）：RunContext 当前任务的即时状态——绑定被测仓库与实例元信息。
  本期复用 core.config.RunContext，不重复造。
- short-term（短期记忆）：子任务检查点——handoff 各阶段结论（Explorer 定位 /
  Coder 补丁 / Reviewer 意见），供同任务内回退重试复用（handoff 的 coder_conclusion
  已是其雏形，的 compress 进一步控制其规模）。
- long-term（长期记忆）：repo 级 JSON（memory_repo/<repo>.json），跑完一条实例沉淀
  （高频改动文件、常见失败、测试命令提示），下一条同 repo 任务注入——跨实例知识复用，
  突破「每条任务都从零探索」的单 Agent 痛点。

本模块实现 long-term 的读写 + 注入渲染；working/short-term 由 RunContext/handoff 承载。
"""
from __future__ import annotations

import json
import os

from core.config import PROJECT_ROOT

_MEMORY_DIR = os.path.join(PROJECT_ROOT, "memory_repo")


def _repo_key(repo: str) -> str:
    return repo.replace("/", "_")


def load_long_term(repo: str) -> dict:
    """读取某 repo 的长期记忆。无则返回空骨架。"""
    path = os.path.join(_MEMORY_DIR, f"{_repo_key(repo)}.json")
    skeleton = {"repo": repo, "hot_files": [], "common_failures": [], "test_hints": []}
    if not os.path.isfile(path):
        return skeleton
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        # 兜底：合并到骨架，避免旧格式缺字段
        return {**skeleton, **data}
    except Exception:
        return skeleton


def save_long_term(repo: str, memory: dict) -> str:
    os.makedirs(_MEMORY_DIR, exist_ok=True)
    path = os.path.join(_MEMORY_DIR, f"{_repo_key(repo)}.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(memory, f, ensure_ascii=False, indent=2)
    return path


def update_long_term(repo: str, *, located_files: list[str] | None = None,
                     failure: str | None = None, test_hint: str | None = None) -> dict:
    """跑完一条实例后沉淀：累计高频文件、记录失败、补测试命令提示（去重 + 封顶）。"""
    mem = load_long_term(repo)
    if located_files:
        for f in located_files:
            if f and f not in mem["hot_files"]:
                mem["hot_files"].append(f)
        mem["hot_files"] = mem["hot_files"][-20:]   # 保留最近 20 个高频文件
    if failure and failure not in mem["common_failures"]:
        mem["common_failures"].append(failure)
        mem["common_failures"] = mem["common_failures"][-10:]
    if test_hint and test_hint not in mem["test_hints"]:
        mem["test_hints"].append(test_hint)
        mem["test_hints"] = mem["test_hints"][-10:]
    save_long_term(repo, mem)
    return mem


def render_for_injection(memory: dict) -> str:
    """把长期记忆渲染成可注入 Explorer/Coder prompt 的提示文本。

    注入后 Explorer 可优先 grep 高频文件、避开历史失败模式，减少重复探索。
    """
    parts = []
    if memory.get("hot_files"):
        parts.append("【该 repo 历史高频改动文件】" + ", ".join(memory["hot_files"][:10]))
    if memory.get("common_failures"):
        parts.append("【历史常见失败模式】" + "; ".join(memory["common_failures"][:5]))
    if memory.get("test_hints"):
        parts.append("【测试命令提示】" + "; ".join(memory["test_hints"]))
    return "\n".join(parts)
