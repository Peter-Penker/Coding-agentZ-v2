"""端到端跑 1 条 SWE-bench 实例（端到端跑通单条实例）。

流程：加载数据集 → 克隆 repo 到 base_commit → 主+4 Subagent 流水线产出补丁
→ 落盘 patch 与 ExecutionTrace → （若有 Docker）权威判分。

用法：
  python run_one.py                       # 默认取一条小仓库实例
  python run_one.py --repo requests       # 指定仓库
  python run_one.py --no-grade            # 只产出补丁与 trace，跳过 Docker 判分
"""
from __future__ import annotations

import argparse
import os

from core.config import RESULTS_DIR
from core.handoff import run_subagent_pipeline_sync
from core.trace import summarize
from eval import grade, repos, subset


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", default=None, help="限定仓库，如 requests/flask/sympy")
    ap.add_argument("--idx", type=int, default=0)
    ap.add_argument("--no-grade", action="store_true", help="跳过 Docker 判分")
    args = ap.parse_args()

    print(">>> 加载 SWE-bench Verified ...")
    ds = subset.load_swe_bench()
    instance = subset.pick_one(ds, repo=args.repo, idx=args.idx)
    print(f">>> 实例：{instance['instance_id']}  repo={instance['repo']}  base={instance['base_commit'][:10]}")

    print(">>> 克隆/复位代码库到 base_commit ...")
    repo_path = repos.setup_repo(instance)

    print(">>> 运行 主+4 Subagent 流水线（Explorer→Coder⇄Reviewer→Tester）...")
    ctx = subset.instance_to_ctx(instance, repo_path)
    trace = run_subagent_pipeline_sync(ctx)
    trace_path = trace.save()
    print(summarize(trace))

    patch = trace.final_patch
    patch_path = os.path.join(RESULTS_DIR, f"patch__{instance['instance_id']}.diff")
    with open(patch_path, "w", encoding="utf-8") as f:
        f.write(patch)
    print(f">>> 补丁已保存：{patch_path}  ({len(patch)} chars)")
    print("---- 补丁预览（前 2000 字符）----")
    print(patch[:2000])

    if not args.no_grade:
        print("\n>>> Docker 沙盒判分（FAIL_TO_PASS / PASS_TO_PASS）...")
        res = grade.grade_from_trace(instance, trace, "subagent")
        print("判分结果：", res)
    else:
        print("\n>>> 已跳过 Docker 判分（--no-grade）")

    print(f"\n>>> Trace: {trace_path}")


if __name__ == "__main__":
    main()
