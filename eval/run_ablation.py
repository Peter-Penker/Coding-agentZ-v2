"""消融：基础版 vs 完整版（callstack 定向重试），AI 判分对比 pass@1。

基础版：跑流水线→补丁→AI 判分（失败即终止，不重试）。
完整版：跑流水线→补丁→AI 判分；若判 NO，把 AI 失败原因反馈 Coder 重跑
   （handoff 读 ctx.extra.failure_feedback 注入 Coder prompt）→再判，最多 max_retries 次。

判分：LLM-as-judge（grade_llm），非 SWE-bench 标准（本地 Python 3.11 不兼容旧 repo，
Docker 标准判分待补）。消融用同一 LLM、同一 prompt 判分，相对差异仍有说服力——
唯一变量仍是「测试失败后的反馈策略」。

用法：python -m eval.run_ablation --n 10 --repo psf/requests [--start 0] [--max_retries 1]
"""
from __future__ import annotations

import argparse
import copy
import json
import os

from core.config import RESULTS_DIR, RunContext
from core.handoff import run_subagent_pipeline_sync
from eval import subset, repos
from eval.grade_llm import grade_llm


def run_one(ctx: RunContext, instance: dict, arm: str, max_retries: int = 1):
    """arm: 'basic' / 'full'。返回 (patch, resolved, reason, n_runs)。"""
    issue = instance["problem_statement"]
    gold = instance.get("patch", "")
    base = instance["base_commit"]

    repos.reset_to_base(ctx.repo_path, base)
    trace = run_subagent_pipeline_sync(ctx)
    patch = trace.final_patch
    n_runs = 1
    resolved, reason = grade_llm(issue, patch, gold)

    if arm == "full":
        for _ in range(max_retries):
            if resolved is not False:
                break
            # 完整版：AI 判失败 → 反馈 Coder 定向重试
            repos.reset_to_base(ctx.repo_path, base)
            ctx2 = copy.deepcopy(ctx)
            ctx2.extra["failure_feedback"] = reason[:1000]
            trace2 = run_subagent_pipeline_sync(ctx2)
            patch = trace2.final_patch
            n_runs += 1
            resolved, reason = grade_llm(issue, patch, gold)
    return patch, resolved, reason, n_runs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=10)
    ap.add_argument("--repo", default="psf/requests")
    ap.add_argument("--max_retries", type=int, default=1)
    ap.add_argument("--start", type=int, default=0, help="从第几条开始（断点续跑）")
    args = ap.parse_args()

    ds = subset.load_swe_bench()
    all_inst = [r for r in ds if r["repo"] == args.repo]
    instances = all_inst[args.start:args.start + args.n]
    print(f">>> 消融：{len(instances)}/{len(all_inst)} 条 {args.repo}（start={args.start}），"
          f"basic vs full(max_retries={args.max_retries})")

    results = {"basic": [], "full": []}
    for i, inst in enumerate(instances):
        print(f"\n[{i + 1}/{len(instances)}] {inst['instance_id']} base={inst['base_commit'][:8]}")
        repo_path = repos.setup_repo(inst)
        ctx = subset.instance_to_ctx(inst, repo_path)
        for arm in ("basic", "full"):
            try:
                patch, resolved, reason, n_runs = run_one(ctx, inst, arm, args.max_retries)
            except Exception as e:  # noqa: BLE001
                patch, resolved, reason, n_runs = "", None, f"ERR:{e}", 0
            results[arm].append({"instance": inst["instance_id"], "resolved": resolved,
                                 "n_runs": n_runs, "patch_chars": len(patch),
                                 "reason": (reason or "")[:150]})
            print(f"  {arm}: resolved={resolved} runs={n_runs} patch={len(patch)}c")

    print("\n=== 消融结果 ===")
    for arm in ("basic", "full"):
        rs = results[arm]
        n_resolved = sum(1 for r in rs if r["resolved"] is True)
        n_valid = sum(1 for r in rs if r["resolved"] is not None)
        rate = n_resolved / n_valid * 100 if n_valid else 0
        print(f"{arm}: {n_resolved}/{n_valid} = {rate:.1f}% (总{len(rs)}条)")

    out = os.path.join(RESULTS_DIR, f"ablation__{args.repo.replace('/', '_')}__n{args.n}.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)
    print(f"\n结果已存：{out}")


if __name__ == "__main__":
    main()
