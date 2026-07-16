"""评测主循环。

在「相同子集、相同模型(DeepSeek)、相同 Docker 判分」下，分别跑：
- baseline（单 Agent）
- subagent（主 + 4 Subagent）
逐条产出补丁 → Docker 判分 → 记录 resolved / token / 耗时 / 失败环节。

用法：
  python -m eval.run_eval --subset 5          # 复杂子集取 5 条
  python -m eval.run_eval --repo requests --idx 0   # 限定仓库取 1 条
"""
from __future__ import annotations

import argparse
import json
import os

from core.config import RESULTS_DIR
from core.handoff import run_subagent_pipeline_sync
from core.trace import summarize
from eval import baseline as baseline_mod
from eval import grade, repos, subset


def _record(row: dict, path: str) -> None:
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def run_one_instance(instance, do_grade: bool = True) -> dict:
    """在单条实例上跑 baseline + subagent，并（可选）Docker 判分。"""
    path = repos.setup_repo(instance)
    base_commit = instance["base_commit"]

    # --- baseline ---
    repos.reset_to_base(path, base_commit)
    ctx = subset.instance_to_ctx(instance, path)
    base_trace = baseline_mod.run_baseline_sync(ctx)
    base_trace.save()
    print(summarize(base_trace))

    # --- subagent ---
    repos.reset_to_base(path, base_commit)
    ctx2 = subset.instance_to_ctx(instance, path)
    sub_trace = run_subagent_pipeline_sync(ctx2)
    sub_trace.save()
    print(summarize(sub_trace))

    row = {
        "instance_id": instance["instance_id"],
        "repo": instance["repo"],
        "baseline_resolved": None,
        "subagent_resolved": None,
        "baseline_patch_chars": len(base_trace.final_patch),
        "subagent_patch_chars": len(sub_trace.final_patch),
        "subagent_review_pass": any(
            s.stage == "review" and s.ok for s in sub_trace.steps
        ),
    }

    if do_grade:
        g_base = grade.grade_from_trace(instance, base_trace, "baseline")
        g_sub = grade.grade_from_trace(instance, sub_trace, "subagent")
        row["baseline_resolved"] = g_base.get("resolved")
        row["subagent_resolved"] = g_sub.get("resolved")
        row["baseline_grade_error"] = g_base.get("error", "")
        row["subagent_grade_error"] = g_sub.get("error", "")
        print(f"[grade] baseline={row['baseline_resolved']} subagent={row['subagent_resolved']}")

    return row


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--subset", type=int, default=0, help="复杂子集条数；0 表示不用子集")
    ap.add_argument("--repo", type=str, default=None, help="限定仓库（如 requests/flask）")
    ap.add_argument("--idx", type=int, default=0, help="在(仓库/全集)中的索引")
    ap.add_argument("--no-grade", action="store_true", help="跳过 Docker 判分（只产出补丁与 trace）")
    args = ap.parse_args()

    ds = subset.load_swe_bench()
    if args.subset > 0:
        instances = subset.pick_complex_subset(ds, n=args.subset)
    elif args.repo:
        instances = [subset.pick_one(ds, repo=args.repo, idx=args.idx)]
    else:
        instances = [subset.pick_one(ds, idx=args.idx)]

    out_csv = os.path.join(RESULTS_DIR, "eval_results.jsonl")
    summary = {"n": 0, "base_resolved": 0, "sub_resolved": 0}
    for inst in instances:
        print(f"\n===== {inst['instance_id']} ({inst['repo']}) =====")
        try:
            row = run_one_instance(inst, do_grade=not args.no_grade)
        except Exception as e:  # noqa: BLE001
            row = {"instance_id": inst["instance_id"], "error": repr(e)}
            print("ERROR:", e)
        _record(row, out_csv)
        summary["n"] += 1
        if row.get("baseline_resolved"):
            summary["base_resolved"] += 1
        if row.get("subagent_resolved"):
            summary["sub_resolved"] += 1

    if summary["n"]:
        summary["base_rate"] = summary["base_resolved"] / summary["n"]
        summary["sub_rate"] = summary["sub_resolved"] / summary["n"]
    print("\n===== SUMMARY =====")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
