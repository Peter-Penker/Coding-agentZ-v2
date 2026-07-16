"""本地 pytest 判分（不用 Docker / WSL2）。

为快速复现：apply test_patch + model_patch 到 repo，本地 pytest 跑 FAIL_TO_PASS /
PASS_TO_PASS。resolved = FTP 全过 且 P2P 不退化（与 SWE-bench 标准定义一致）。

局限：本地需装 repo 依赖（requests/flask 等小 repo 可行；django/sympy/matplotlib
在 Windows 装依赖 + 兼容性差）。本地跑不通的实例 resolved=None（环境限制，非补丁错）。
Docker 标准判分见 grade.py（更权威，但需 WSL2 + swebench harness）。
"""
from __future__ import annotations

import json
import os
import subprocess


def _git(repo: str, *args, timeout: int = 120) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=timeout)


def _apply_patch(repo: str, patch_text: str) -> tuple[bool, str]:
    """git apply 补丁到 repo。"""
    r = subprocess.run(["git", "-C", repo, "apply", "--whitespace=nowarn", "-"],
                       input=patch_text, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=120)
    return r.returncode == 0, r.stderr


def _run_pytest(repo: str, test_node: str, timeout: int = 300) -> tuple[bool, str]:
    """跑单个测试节点，返回 (passed, output)。"""
    try:
        r = subprocess.run(
            ["python", "-m", "pytest", "-x", "-q", "--tb=short", "--no-header", test_node],
            cwd=repo, capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=timeout,
        )
        out = (r.stdout or "") + (r.stderr or "")
        return r.returncode == 0, out
    except subprocess.TimeoutExpired:
        return False, "TIMEOUT"
    except Exception as e:  # noqa: BLE001
        return False, f"ERROR: {e}"


def _parse_list(raw) -> list[str]:
    if isinstance(raw, list):
        return raw
    if not raw:
        return []
    try:
        return json.loads(raw)
    except Exception:
        return []


def grade_local(instance: dict, patch: str, repo_path: str,
                pytest_timeout: int = 300) -> dict:
    """本地判分：reset→apply test_patch→apply model_patch→pytest。

    返回 {resolved, ftp_pass, p2p_pass, error, instance_id}。
    resolved=None 表示本地环境跑不通（不计入解决率分母）。
    """
    instance_id = instance["instance_id"]
    base = instance["base_commit"]
    test_patch = instance.get("test_patch", "") or ""
    ftp = _parse_list(instance.get("FAIL_TO_PASS"))
    p2p = _parse_list(instance.get("PASS_TO_PASS"))

    # 1. reset to base_commit
    _git(repo_path, "checkout", ".")
    _git(repo_path, "clean", "-fd")
    _git(repo_path, "checkout", base)

    # 2. apply test_patch（gold 测试）
    if test_patch:
        ok, err = _apply_patch(repo_path, test_patch)
        if not ok:
            return {"resolved": None, "instance_id": instance_id,
                    "error": f"test_patch apply 失败: {err[:300]}"}

    # 3. apply model_patch（系统补丁）
    if patch and patch.strip():
        ok, err = _apply_patch(repo_path, patch)
        if not ok:
            return {"resolved": False, "instance_id": instance_id,
                    "error": f"model_patch apply 失败: {err[:300]}"}

    # 4. FAIL_TO_PASS
    ftp_results: dict[str, bool] = {}
    for t in ftp:
        passed, _ = _run_pytest(repo_path, t, pytest_timeout)
        ftp_results[t] = passed
    ftp_all_pass = bool(ftp) and all(ftp_results.values())

    # 5. PASS_TO_PASS（不退化）
    p2p_results: dict[str, bool] = {}
    for t in p2p:
        passed, _ = _run_pytest(repo_path, t, pytest_timeout)
        p2p_results[t] = passed
    p2p_ok = all(p2p_results.values()) if p2p else True

    resolved = bool(ftp_all_pass and p2p_ok)
    return {"resolved": resolved, "instance_id": instance_id,
            "ftp_pass": ftp_results, "p2p_pass": p2p_results,
            "ftp_all": ftp_all_pass, "p2p_ok": p2p_ok, "error": ""}


if __name__ == "__main__":
    # 自测：对 psf__requests-1142 本地判分（用已产出的补丁）
    import sys
    from eval import subset
    from core.config import REPOS_DIR, RESULTS_DIR

    ds = subset.load_swe_bench()
    inst = subset.pick_one(ds, repo="psf/requests", idx=0)
    repo_path = os.path.join(REPOS_DIR, f"psf_requests_{inst['base_commit'][:10]}")
    patch_path = os.path.join(RESULTS_DIR, f"patch__{inst['instance_id']}.diff")
    with open(patch_path, encoding="utf-8") as f:
        patch = f.read()
    print(f">>> 本地判分 {inst['instance_id']}")
    res = grade_local(inst, patch, repo_path)
    print(json.dumps({k: v for k, v in res.items() if k not in ("ftp_pass", "p2p_pass")},
                     ensure_ascii=False, indent=2))
    print("FTP:", res.get("ftp_pass"))
    print("P2P:", res.get("p2p_pass"))
