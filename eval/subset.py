"""SWE-bench Verified 数据集加载与子集筛选。

- load_swe_bench(): 拉取 princeton-nlp/SWE-bench_Verified（HuggingFace，500 道）。
- pick_complex_subset(): 按「改动文件多 / 测试点多 / 描述长」筛复杂任务子集
  （最能体现 Subagent 价值的子集）。
- pick_one(): 选一条适合端到端 demo 的小仓库实例。
"""
from __future__ import annotations

import os


def load_swe_bench():
    """加载 SWE-bench Verified test split。首次会从 HuggingFace 下载（约几十 MB）。"""
    from datasets import load_dataset
    return load_dataset("princeton-nlp/SWE-bench_Verified", split="test")


def _n_files_changed(instance) -> int:
    """用 gold patch 的 diff 估算改动文件数（复杂度代理）。"""
    diff = instance.get("patch", "") or ""
    return sum(1 for line in diff.splitlines() if line.startswith("diff --git"))


def pick_complex_subset(ds, n: int = 20):
    """复杂任务子集：改动文件 >=2 或 FAIL_TO_PASS 点 >=2，按复杂度降序取前 n。"""
    rows = list(ds)
    def complexity(r):
        return _n_files_changed(r) * 2 + len(r.get("FAIL_TO_PASS_list") or r.get("FAIL_TO_PASS") or [])

    def is_complex(r):
        ftp = r.get("FAIL_TO_PASS_list") or r.get("FAIL_TO_PASS") or []
        return _n_files_changed(r) >= 2 or len(ftp) >= 2

    cand = [r for r in rows if is_complex(r)]
    cand.sort(key=complexity, reverse=True)
    return cand[:n]


def _parse_ftp(instance) -> list[str]:
    """FAIL_TO_PASS 在数据集中可能是 JSON 字符串。"""
    import json
    raw = instance.get("FAIL_TO_PASS")
    if isinstance(raw, list):
        return raw
    try:
        return json.loads(raw)
    except Exception:
        return []


def pick_one(ds, repo: str | None = None, idx: int = 0):
    """挑一条实例做端到端 demo。

    repo: 限定仓库（如 'requests'/'flask'），便于克隆；None 则取全集第 idx 条。
    """
    rows = list(ds)
    if repo:
        cand = [r for r in rows if r["repo"] == repo]
        if not cand:
            raise ValueError(f"未找到 repo={repo} 的实例")
        return cand[idx % len(cand)]
    return rows[idx]


def instance_to_ctx(instance, repo_path: str):
    """把 SWE-bench 实例字段映射为我们的 RunContext。"""
    from core.config import RunContext
    return RunContext(
        repo_path=repo_path,
        instance_id=instance["instance_id"],
        problem_statement=instance["problem_statement"],
        fail_to_pass=_parse_ftp(instance),
        pass_to_pass=_parse_ftp_like(instance.get("PASS_TO_PASS")),
        base_commit=instance.get("base_commit", ""),
        extra={
            "repo": instance["repo"],
            "version": instance.get("version", ""),
            "environment_setup_commit": instance.get("environment_setup_commit", ""),
        },
    )


def _parse_ftp_like(raw) -> list[str]:
    import json
    if isinstance(raw, list):
        return raw
    if not raw:
        return []
    try:
        return json.loads(raw)
    except Exception:
        return []
