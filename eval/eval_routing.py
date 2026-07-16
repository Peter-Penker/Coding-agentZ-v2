"""多模型路由的隔离消融。

固定多 Agent 架构，唯一变量是模型选择策略——
  A) 全强模型基线：所有 Subagent 用 MODEL_STRONG
  B) 角色级路由：按职责配轻/强（Coder/Reviewer 强，Explorer/Tester/Orchestrator 轻）
对比 token / 延迟 / 成本 / resolved，量化路由收益。

**不混入架构主对比**：架构对比（单 vs 多 Agent）固定单模型（控制变量）；
本脚本固定架构，唯一变量是模型策略——两个对比各自隔离，结论不互相污染。

判分：默认用 grade_llm（LLM-as-judge）复判 resolved，本地 Tester 信号作 fallback；
非 SWE-bench 标准（标准 Docker 判分待 WSL2）。但成本/延迟/token 是从 trace 实测累加的，
相对差异即路由收益的核心证据（成本随 token 近似线性）。

⚠️ 前置条件：要测出真实路由收益，需先在 .env 把 MODEL_STRONG 设成比 MODEL_LIGHT 更强
的模型（如 deepseek-reasoner），使 is_routing_active()==True；否则两臂模型相同，
B 臂等价于 A 臂（控制变量基线，脚本会告警）。

用法：
  python -m eval.eval_routing --subset 10 --repo psf/requests
  python -m eval.eval_routing --subset 5 --no-llm-grade   # 跳过 LLM 判分，只比 token/延迟
"""
from __future__ import annotations

import argparse
import json
import os

from core.config import (RESULTS_DIR, MODEL_LIGHT, MODEL_STRONG,
                         is_routing_active)
from core.handoff import run_subagent_pipeline_sync
from core.observability import estimate_cost_usd
from eval import subset, repos
from eval.grade_llm import grade_llm


def _trace_metrics(trace) -> tuple[int, float, float, int, int]:
    """从 ExecutionTrace 累加 (total_tokens, latency_s, cost_usd, input_tokens, output_tokens)。

    token 与延迟是实测（各 stage step 的 usage / elapsed_s）；成本按 DEEPSEEK_MODEL
    统一单价估算（A/B 臂若用不同模型，单价可在 observability._PRICE_PER_M 校准）。
    """
    inp = sum((s.usage.get("input") or 0) for s in trace.steps)
    out = sum((s.usage.get("output") or 0) for s in trace.steps)
    total = sum((s.usage.get("total") or 0) for s in trace.steps) or (inp + out)
    latency = sum(s.elapsed_s for s in trace.steps)
    cost = estimate_cost_usd("", inp, out)   # 传空串走默认单价；可校准
    return total, latency, cost, inp, out


def run_arm(arm: str, instances: list, grade_with_llm: bool = True) -> dict:
    """跑一个实验臂：A=全强模型(strong) / B=角色级路由(role)。"""
    policy = "strong" if arm == "A" else "role"
    agg = {"arm": arm, "policy": policy, "n": 0, "tokens": 0, "input": 0,
           "output": 0, "latency_s": 0.0, "cost_usd": 0.0,
           "resolved": 0, "resolved_judged": 0}

    for inst in instances:
        repo_path = repos.setup_repo(inst)
        repos.reset_to_base(repo_path, inst["base_commit"])
        ctx = subset.instance_to_ctx(inst, repo_path)
        ctx.extra["model_policy"] = policy           # 透传给 build_all_agents
        try:
            trace = run_subagent_pipeline_sync(ctx)
        except Exception as e:  # noqa: BLE001
            print(f"  [臂{arm}] {inst['instance_id']} ERR: {e}")
            continue

        total, lat, cost, inp, out = _trace_metrics(trace)
        agg["n"] += 1
        agg["tokens"] += total
        agg["input"] += inp
        agg["output"] += out
        agg["latency_s"] += lat
        agg["cost_usd"] += cost

        resolved = trace.resolved                       # 本地 Tester 信号
        if grade_with_llm and trace.final_patch.strip():
            resolved, _ = grade_llm(inst["problem_statement"],
                                    trace.final_patch, inst.get("patch", ""))
        if resolved is True:
            agg["resolved"] += 1
        if resolved is not None:
            agg["resolved_judged"] += 1
        print(f"  [臂{arm}] {inst['instance_id']}: tokens={total} "
              f"lat={lat:.0f}s cost=${cost:.4f} resolved={resolved}")

    return agg


def _pct(a: float, b: float) -> float:
    """B 相对 A 的降幅百分比（正=降）。"""
    return (a - b) / a * 100 if a else 0.0


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--subset", type=int, default=10, help="子集大小")
    ap.add_argument("--repo", default="psf/requests", help="限定仓库（空串=全集复杂子集）")
    ap.add_argument("--start", type=int, default=0, help="起始索引（断点续跑）")
    ap.add_argument("--no-llm-grade", action="store_true", help="跳过 LLM 判分，只比 token/延迟")
    args = ap.parse_args()

    print(f"模型策略：A=全强({MODEL_STRONG})  vs  B=角色级路由(轻={MODEL_LIGHT} / 强={MODEL_STRONG})")
    if not is_routing_active():
        print("⚠️  MODEL_LIGHT == MODEL_STRONG：B 臂等价于 A 臂（控制变量基线）。")
        print("   要测真实路由收益，请在 .env 把 MODEL_STRONG 设成更强模型（如 deepseek-reasoner）。\n")
    print(f"角色级策略：Coder/Reviewer→强 | Explorer/Tester/Orchestrator→轻\n")

    ds = subset.load_swe_bench()
    if args.repo:
        all_inst = [r for r in ds if r["repo"] == args.repo]
    else:
        all_inst = subset.pick_complex_subset(ds, n=500)
    instances = all_inst[args.start:args.start + args.subset]
    print(f">>> 路由消融：{len(instances)} 条（repo={args.repo or '复杂子集'}，start={args.start}）\n")

    arms = {arm: run_arm(arm, instances, grade_with_llm=not args.no_llm_grade)
            for arm in ("A", "B")}

    print("\n=== 路由消融结果 ===")
    for arm in ("A", "B"):
        a = arms[arm]
        print(f"臂{arm}({a['policy']:6}): n={a['n']} "
              f"tokens={a['tokens']:,} latency={a['latency_s']:.0f}s "
              f"cost=${a['cost_usd']:.4f} resolved={a['resolved']}/{a['resolved_judged']}")

    A, B = arms["A"], arms["B"]
    print(f"\nB(角色级路由) vs A(全强)："
          f"tokens {_pct(A['tokens'], B['tokens']):+.1f}%  "
          f"latency {_pct(A['latency_s'], B['latency_s']):+.1f}%  "
          f"cost {_pct(A['cost_usd'], B['cost_usd']):+.1f}%")
    print("（正=路由相对全强下降，即路由节省；token/延迟为 trace 实测，成本按统一单价估可校准）")

    out = os.path.join(RESULTS_DIR,
                       f"routing__{(args.repo or 'complex').replace('/', '_')}__n{args.subset}.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump({"arms": arms,
                   "routing_active": is_routing_active(),
                   "note": "token/延迟为 trace 实测；成本按统一单价估算可在 observability._PRICE_PER_M 校准；"
                           "resolved 为 LLM 判分（非 SWE-bench Docker 标准）"},
                  f, ensure_ascii=False, indent=2)
    print(f"\n结果已存：{out}")


if __name__ == "__main__":
    main()
