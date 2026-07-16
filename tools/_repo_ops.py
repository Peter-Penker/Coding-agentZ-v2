"""工具的纯函数实现（单一事实来源）。

repo_tools.py 用 @function_tool（OpenAI 协议）包装一次；
mcp_servers.py 用 FastMCP（MCP 协议）再包装一次。
两层只是协议适配，语义全部来自这里，避免两套实现漂移。
"""
from __future__ import annotations

import fnmatch
import os
import re
import subprocess

_READ_CAP = 200_000
_GREP_HEAD = 40
_GREP_FILES_CAP = 30

_SKIP_DIRS = {".git", ".venv", "__pycache__", "node_modules", ".mypy_cache",
              ".pytest_cache", "build", "dist", ".eggs"}


def _safe_path(repo_path: str, rel: str) -> str:
    base = os.path.abspath(repo_path)
    rel = rel.strip().lstrip("/").lstrip("\\")
    cand = rel if os.path.isabs(rel) else os.path.join(base, rel)
    cand = os.path.abspath(cand)
    if not cand.startswith(base):
        raise PermissionError(f"路径越界，禁止访问仓库外: {rel}")
    return cand


# 安全：_safe_path 防「路径越界」（仓库外），_is_sensitive 防
# 「敏感路径写入」——即便在仓库内，也拒绝写凭据/后门/供应链相关文件。
_SENSITIVE_SUFFIXES = (
    ".ssh/authorized_keys", ".env", ".gitconfig", ".npmrc", ".pypirc",
    "id_rsa", "id_ed25519", "id_ecdsa",
)
_SENSITIVE_PARTS = (".git/hooks", ".github/workflows", ".git/config")


def _is_sensitive(rel_path: str) -> bool:
    """是否命中敏感路径黑名单（凭据窃取 / 持久化后门 / CI 供应链）。"""
    p = rel_path.replace("\\", "/").lower()
    if any(p.endswith(s) for s in _SENSITIVE_SUFFIXES):
        return True
    if any(part in p for part in _SENSITIVE_PARTS):
        return True
    return False


def _truncate(s: str, cap: int) -> str:
    return s if len(s) <= cap else s[:cap] + f"\n...[truncated {len(s) - cap} chars]"


def list_dir(repo_path: str, path: str = ".") -> str:
    try:
        p = _safe_path(repo_path, path)
        out = []
        for n in sorted(os.listdir(p)):
            tag = "DIR " if os.path.isdir(os.path.join(p, n)) else "FILE"
            out.append(f"{tag} {n}")
        return "\n".join(out) if out else "(empty)"
    except Exception as e:
        return f"ERROR: {e}"


def read_file(repo_path: str, path: str, max_lines: int = 0) -> str:
    try:
        p = _safe_path(repo_path, path)
        with open(p, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()
        if max_lines and max_lines > 0:
            content = "\n".join(content.splitlines()[:max_lines])
        return _truncate(content, _READ_CAP)
    except Exception as e:
        return f"ERROR: {e}"


def grep(repo_path: str, pattern: str, glob: str = "*.py") -> str:
    try:
        rx = re.compile(pattern)
    except re.error as e:
        return f"ERROR regex: {e}"
    hits: list[str] = []
    for root, dirs, files in os.walk(repo_path):
        dirs[:] = [d for d in dirs if d not in _SKIP_DIRS]
        for fn in files:
            if not fnmatch.fnmatch(fn, glob):
                continue
            fp = os.path.join(root, fn)
            try:
                with open(fp, "r", encoding="utf-8", errors="replace") as f:
                    for i, line in enumerate(f, 1):
                        if rx.search(line):
                            rel = os.path.relpath(fp, repo_path)
                            hits.append(f"{rel}:{i}: {line.rstrip()[:200]}")
                            break
            except Exception:
                continue
        if len({h.split(':', 1)[0] for h in hits}) >= _GREP_FILES_CAP:
            break
    if not hits:
        return "(no matches)"
    return _truncate("\n".join(hits[:_GREP_HEAD * 5]), _READ_CAP)


def write_file(repo_path: str, path: str, content: str) -> str:
    try:
        if _is_sensitive(path):
            return f"BLOCKED: 拒绝写入敏感路径 {path}（安全策略，防凭据/后门）"
        p = _safe_path(repo_path, path)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            f.write(content)
        return f"wrote {len(content)} chars -> {path}"
    except Exception as e:
        return f"ERROR: {e}"


def str_replace(repo_path: str, path: str, old_str: str, new_str: str) -> str:
    """精确替换：在文件中找到**唯一**的 old_str，替换为 new_str。

    相比整文件重写（write_file），它只改动必要片段，避免 LLM 重写整个文件导致
    内容丢失/巨型 diff——这也是 mini-swe-agent / OpenHands 等真实 SWE agent 的做法。
    - old_str 必须在文件中唯一出现（否则报错，要求扩大上下文）；
    - old_str 与 new_str 相等视为无操作。
    """
    try:
        if _is_sensitive(path):
            return f"BLOCKED: 拒绝修改敏感路径 {path}（安全策略）"
        p = _safe_path(repo_path, path)
        with open(p, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()
        if old_str == new_str:
            return "no-op: old_str == new_str"
        n = content.count(old_str)
        if n == 0:
            return f"ERROR: old_str 未在 {path} 中找到（请先 read_file 确认确切文本）"
        if n > 1:
            return f"ERROR: old_str 在 {path} 中出现 {n} 次，不唯一（请扩大 old_str 上下文使其唯一）"
        new_content = content.replace(old_str, new_str, 1)
        with open(p, "w", encoding="utf-8") as f:
            f.write(new_content)
        return f"replaced 1 occurrence in {path} ({len(old_str)}->{len(new_str)} chars)"
    except Exception as e:
        return f"ERROR: {e}"


def run_tests(repo_path: str, test_path: str = "") -> str:
    # 安全：subprocess 用 list 形式（非 shell=True），test_path 作为单个参数传给
    # pytest，不会被 shell 解析为命令分隔/注入；_safe_path 把 target 限定在仓库内。
    # --tb=short 让失败 traceback 更结构化（服务 callstack 归因）。
    try:
        target = _safe_path(repo_path, test_path) if test_path else repo_path
        proc = subprocess.run(
            ["python", "-m", "pytest", "-x", "-q", "--tb=short", target],
            cwd=repo_path, capture_output=True, text=True,
            timeout=180, encoding="utf-8", errors="replace",
        )
        out = (proc.stdout or "") + (proc.stderr or "")
        tail = "\n".join(out.splitlines()[-60:])
        return f"returncode={proc.returncode}\n{tail}"
    except subprocess.TimeoutExpired:
        return "TIMEOUT (180s)"
    except Exception as e:
        return f"ERROR: {e}"


def git_diff(repo_path: str) -> str:
    try:
        proc = subprocess.run(
            ["git", "diff", "--no-color"], cwd=repo_path,
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        return proc.stdout
    except Exception as e:
        return f"ERROR git diff: {e}"


def reset_repo(repo_path: str) -> None:
    for cmd in (["git", "checkout", "."], ["git", "clean", "-fd"]):
        try:
            subprocess.run(cmd, cwd=repo_path, capture_output=True, text=True, timeout=60)
        except Exception:
            pass
