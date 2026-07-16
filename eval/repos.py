"""被测代码库的克隆与复位（SWE-bench 每条实例指向某 repo 的某 base_commit）。"""
from __future__ import annotations

import os
import subprocess

from core.config import REPOS_DIR


def _run(cmd, cwd=None, timeout=600):
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=timeout)


def _find_existing_clone(repo: str) -> str | None:
    """找 REPOS_DIR 下同 repo 的已有 clone（任意 commit 路径），复用其 .git。"""
    prefix = repo.replace("/", "_") + "_"
    if not os.path.isdir(REPOS_DIR):
        return None
    for name in os.listdir(REPOS_DIR):
        if name.startswith(prefix) and os.path.isdir(os.path.join(REPOS_DIR, name, ".git")):
            return os.path.join(REPOS_DIR, name)
    return None


def setup_repo(instance, force_clone: bool = False) -> str:
    """克隆 repo 并 checkout 到 base_commit，返回本地路径。

    用 --filter=blob:none 做无内容克隆（只拉提交/树），checkout 时按需取 blob，
    比全量克隆快很多，适合多次实验。同 repo 的不同 commit 复用已有 clone
    （fetch + checkout），避免重复 clone（github 时通时断）。
    """
    repo = instance["repo"]
    commit = instance["base_commit"]
    name = f"{repo.replace('/', '_')}_{commit[:10]}"
    path = os.path.join(REPOS_DIR, name)

    if force_clone and os.path.isdir(path):
        import shutil
        shutil.rmtree(path, ignore_errors=True)

    if not os.path.isdir(os.path.join(path, ".git")):
        # 同 repo 复用已有 clone（任意 commit 路径），fetch+checkout 不同 commit
        existing = _find_existing_clone(repo)
        if existing:
            path = existing
        else:
            url = f"https://github.com/{repo}.git"
            _run(["git", "clone", "--filter=blob:none", url, path], timeout=1800)

    # 复位到 base_commit（丢弃上次实验的改动）。fetch 放 try：复用已克隆仓库时本地
    # 已有 base_commit 对象，fetch 失败/超时（github 不稳）也不阻塞 checkout——离线友好。
    try:
        _run(["git", "fetch", "--all"], cwd=path, timeout=120)
    except Exception as e:  # noqa: BLE001
        print(f"[setup_repo] fetch 警告（忽略，用本地对象继续）: {e}")
    _run(["git", "checkout", "."], cwd=path)
    _run(["git", "clean", "-fd"], cwd=path)
    _run(["git", "checkout", commit], cwd=path, timeout=300)
    return path


def reset_to_base(path: str, commit: str) -> None:
    """实验前把仓库复位到 base_commit 的干净状态。"""
    _run(["git", "checkout", "."], cwd=path)
    _run(["git", "clean", "-fd"], cwd=path)
    _run(["git", "checkout", commit], cwd=path, timeout=300)
