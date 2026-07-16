"""用已保存的补丁对单条实例做 Docker 判分（不重跑 agent 流水线，省 API）。

用法：
  python grade_one.py --repo psf/requests --idx 0
  python grade_one.py --repo psf/requests --idx 0 --tag baseline --patch results/patch__....diff
"""
from __future__ import annotations

import argparse
import json
import os

from datasets import load_dataset

from eval.subset import pick_one
from eval.grade import grade_instance


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", default="psf/requests")
    ap.add_argument("--idx", type=int, default=0)
    ap.add_argument("--patch", default=None, help="补丁文件；默认 results/patch__<instance>.diff")
    ap.add_argument("--tag", default="subagent")
    args = ap.parse_args()

    ds = load_dataset("princeton-nlp/SWE-bench_Verified", split="test")
    inst = pick_one(ds, repo=args.repo, idx=args.idx)
    iid = inst["instance_id"]
    patch_path = args.patch or os.path.join("results", f"patch__{iid}.diff")
    patch = open(patch_path, encoding="utf-8").read()

    print(f">>> Docker 判分 {iid}  patch={len(patch)} chars  (from {patch_path})")
    r = grade_instance(inst, patch, args.tag)
    summary = {k: r[k] for k in ("resolved", "error", "report_path") if k in r}
    print("结果:", json.dumps(summary, ensure_ascii=False))
    if r.get("detail"):
        print("detail:", json.dumps(r["detail"], ensure_ascii=False)[:800])


if __name__ == "__main__":
    main()
