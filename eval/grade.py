"""Docker 沙盒判分。

resolved 的权威定义：补丁使 FAIL_TO_PASS 测试全部通过，且 PASS_TO_PASS 不退化。
判分在 Docker 沙盒执行（SWE-bench 官方 harness），保证可复现、与单 Agent 基线公平。

【平台说明】
- swebench harness 只能在 Linux 运行（依赖 unix-only 的 `resource` 模块）。
- Linux/macOS：直接 `python -m swebench.harness.run_evaluation`。
- Windows：自动经 WSL2（Ubuntu-22.04）执行 harness，docker 引擎由
  Docker Desktop 的 WSL 集成提供。判分前会检查 WSL2 / docker / swebench 是否就绪，
  未就绪则返回 resolved=None 并给出可执行的修复指引（绝不伪造结果）。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys

from core.config import PROJECT_ROOT, RESULTS_DIR

WSL_DISTRO = os.environ.get("WSL_DISTRO", "Ubuntu-22.04")


# ---------------- 通用可用性检查 ----------------
def _run(cmd, timeout=30):
    return subprocess.run(cmd, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=timeout)


def _docker_available() -> bool:
    try:
        return _run(["docker", "info"]).returncode == 0
    except Exception:
        return False


def _wsl_available() -> bool:
    if sys.platform != "win32":
        return False
    try:
        r = _run(["wsl", "-d", WSL_DISTRO, "--", "echo", "ok"])
        return r.returncode == 0 and "ok" in r.stdout
    except Exception:
        return False


def _wsl_docker_ok() -> bool:
    try:
        return _run(["wsl", "-d", WSL_DISTRO, "--", "docker", "info"]).returncode == 0
    except Exception:
        return False


def _wsl_swebench_ok() -> bool:
    try:
        r = _run(["wsl", "-d", WSL_DISTRO, "--", "python3", "-c", "import swebench"])
        return r.returncode == 0
    except Exception:
        return False


def _to_wsl_path(win_path: str) -> str:
    """C:\\Users\\... -> /mnt/c/Users/..."""
    p = os.path.abspath(win_path)
    drive = p[0].lower()
    rest = p[2:].replace("\\", "/")
    return f"/mnt/{drive}{rest}"


# ---------------- 预测文件 ----------------
def write_predictions(instance_id: str, patch: str, model_tag: str, out_dir: str | None = None) -> str:
    out_dir = out_dir or RESULTS_DIR
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, f"preds__{model_tag}.jsonl")
    row = {"instance_id": instance_id, "model_name_or_path": model_tag, "model_patch": patch}
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    return path


# ---------------- 数据集本地化（绕开 HuggingFace 网络问题）----------------
DATASET_JSON = os.path.join(RESULTS_DIR, "swebench_verified_test.json")


def _ensure_dataset_json() -> str:
    """把 SWE-bench Verified 转储为本地 JSON，harness 的 -d 支持读 JSON 文件，
    从而完全绕开 huggingface_hub 的网络下载（国内 HF 访问不稳定）。"""
    if os.path.exists(DATASET_JSON):
        return DATASET_JSON
    from datasets import load_dataset
    ds = load_dataset("princeton-nlp/SWE-bench_Verified", split="test")
    with open(DATASET_JSON, "w", encoding="utf-8") as f:
        import json as _json
        _json.dump([dict(r) for r in ds], f)
    return DATASET_JSON


# ---------------- harness 调用 ----------------
def _harness_args(pred_path: str, instance_id: str, run_id: str,
                  report_dir: str, dataset_path: str) -> list[str]:
    """swebench 4.x run_evaluation 参数（不含 `python3 -m ...` 前缀）。"""
    return [
        "-m", "swebench.harness.run_evaluation",
        "-d", dataset_path,           # 本地 JSON，绕开 HF
        "-p", pred_path,
        "-i", instance_id,
        "--max_workers", "1",
        "-t", "1800",
        "-id", run_id,
        "--report_dir", report_dir,
        "--cache_level", "none",
    ]


def grade_instance(instance, patch: str, model_tag: str = "subagent",
                   out_dir: str | None = None) -> dict:
    """对一条实例做 Docker 判分。返回 {resolved, report_path, error, detail?}。"""
    out_dir = out_dir or RESULTS_DIR
    os.makedirs(out_dir, exist_ok=True)
    logs_dir = os.path.join(out_dir, "logs")
    instance_id = instance["instance_id"]
    run_id = f"{model_tag}__{instance_id}"

    if not patch or not patch.strip():
        return {"resolved": False, "error": "empty patch", "report_path": ""}

    # 1) 写预测文件
    pred_path = os.path.join(out_dir, f"preds__{model_tag}__{instance_id}.jsonl")
    with open(pred_path, "w", encoding="utf-8") as f:
        f.write(json.dumps({
            "instance_id": instance_id,
            "model_name_or_path": model_tag,
            "model_patch": patch,
        }, ensure_ascii=False) + "\n")

    # 2) 选择执行路径 + 前置检查
    if sys.platform == "win32":
        if not _wsl_available():
            return _missing("WSL2 不可用：请先 `wsl --install` 安装 WSL2 Ubuntu。", pred_path)
        if not _wsl_docker_ok():
            return _missing(
                "WSL2 内 docker 不可用：请在 WSL2 里启动 docker（或安装 Docker Desktop 并开启 "
                + WSL_DISTRO + " 的 WSL 集成）。", pred_path)
        if not _wsl_swebench_ok():
            return _missing(
                "WSL2 内未安装 swebench：请在 WSL2 里执行 "
                "`pip3 install --user swebench`（harness 依赖 unix-only 的 resource 模块，"
                "只能跑在 Linux/WSL2）。", pred_path)
        wsl_pred = _to_wsl_path(pred_path)
        wsl_out = _to_wsl_path(out_dir)
        wsl_dataset = _to_wsl_path(_ensure_dataset_json())
        argv = _harness_args(wsl_pred, instance_id, run_id, wsl_out, wsl_dataset)
        # 仍保留代理环境（harness 在拉镜像/解析 spec 时若有网络请求可走代理）；
        # 数据集已本地化，不再依赖 HuggingFace；ghcr.io 镜像在 WSL2 直连可达。
        proxy_setup = (
            "GW=$(ip route show default | awk '{{print $3}}' | head -1); "
            "export HTTP_PROXY=http://$GW:7890 HTTPS_PROXY=http://$GW:7890 "
            "http_proxy=http://$GW:7890 https_proxy=http://$GW:7890 "
            "NO_PROXY=localhost,127.0.0.1 no_proxy=localhost,127.0.0.1; "
        )
        # 在 WSL 内 cd 到 out_dir，使 report/logs 落在可被 Windows 侧读取的位置
        inner = proxy_setup + f"cd {wsl_out} && python3 " + " ".join(argv)
        cmd = ["wsl", "-d", WSL_DISTRO, "--", "bash", "-lc", inner]
    else:
        if not _docker_available():
            return _missing("Docker 不可用：请启动 docker daemon 后重跑。", pred_path)
        cmd = [sys.executable] + _harness_args(pred_path, instance_id, run_id, out_dir, _ensure_dataset_json())

    # 3) 执行（首次会拉取/构建镜像，可能数十分钟）
    try:
        subprocess.run(cmd, check=False, timeout=3600)
    except subprocess.TimeoutExpired:
        return {"resolved": None, "error": "harness 超时(3600s)", "report_path": "", "pred_path": pred_path}

    # 4) 解析判分报告（logs/run_evaluation/<run_id>/<model>/<instance>/report.json）
    #    结构：{<instance_id>: {"resolved": bool, "tests_status": {...}, ...}}
    report_path = _find_report(logs_dir, instance_id, run_id)
    if report_path and os.path.exists(report_path):
        with open(report_path, "r", encoding="utf-8") as f:
            rep = json.load(f)
        rec = rep.get(instance_id, {}) if isinstance(rep, dict) else {}
        return {
            "resolved": bool(rec.get("resolved", False)),
            "report_path": report_path,
            "error": "",
            "detail": rec,
            "pred_path": pred_path,
        }
    return {"resolved": None,
            "error": "未找到判分报告（镜像可能构建失败/网络问题，检查 results/logs）。",
            "report_path": "", "pred_path": pred_path}


def _missing(msg: str, pred_path: str) -> dict:
    return {"resolved": None, "error": msg, "report_path": "", "pred_path": pred_path}


def _find_report(logs_dir: str, instance_id: str, run_id: str) -> str:
    """递归找 report.json（swebench 4.x 路径：logs/run_evaluation/<run_id>/<model>/<id>/report.json）。"""
    if not os.path.isdir(logs_dir):
        return ""
    hits = []
    for root, _d, files in os.walk(logs_dir):
        if "report.json" in files and instance_id in root:
            hits.append(os.path.join(root, "report.json"))
    return hits[0] if hits else ""


def grade_from_trace(instance, trace, model_tag: str | None = None) -> dict:
    """便捷封装：从 ExecutionTrace 跑判分。"""
    return grade_instance(instance, trace.final_patch,
                          model_tag=model_tag or trace.system)
