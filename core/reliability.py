"""可靠性基础设施：瞬态重试 / token 硬预算 / 全链路 deadline / 熔断降级。

核心原则：
- 只对瞬态错误（429/Timeout/ConnectionError/5xx/overload）退避重试；确定性错误
  （MaxTurnsExceeded、补丁为空、路径越界、old_str 未找到）直接降级——重试无益
  只会浪费预算。
- 指数退避 + 全抖动（full jitter），避免惊群。
- token 硬预算 + 全链路 deadline：超限即熔断整条流水线，防 runaway / 成本失控。
- 熔断器：连续 N 次阶段失败触发降级（跳过该阶段或回退单 Agent）。

纯标准库实现，不强制外部依赖；生产环境可平滑替换 backoff_delay 为 tenacity。
"""
from __future__ import annotations

import random
import time
from dataclasses import dataclass

# ---------- 瞬态错误识别 ----------
_TRANSIENT_HINTS = ("429", "rate limit", "timeout", "timed out", "connection",
                    "temporar", "overload", "unavailable", "503", "502", "500", "reset")
# 这些异常是确定性失败，重试无益：轮次耗尽 / 越权 / 参数非法 / 状态缺失 / 断言
_DETERMINISTIC_NAMES = {"MaxTurnsExceeded", "PermissionError", "ValueError",
                        "KeyError", "AssertionError", "FileNotFoundError"}


def is_transient(exc: BaseException) -> bool:
    """该异常是否值得退避重试。确定性失败返回 False。"""
    name = type(exc).__name__
    if name in _DETERMINISTIC_NAMES:
        return False
    if name in {"TimeoutError", "ConnectionError", "AsyncTimeoutError",
                "ConnectionResetError", "ServerTimeoutError", "ReadTimeoutError"}:
        return True
    msg = (str(exc) or "").lower()
    return any(h in msg for h in _TRANSIENT_HINTS)


def backoff_delay(attempt: int, base: float = 1.0, cap: float = 16.0) -> float:
    """指数退避 + 全抖动：[0, min(cap, base*2^attempt)) 区间随机，防惊群。

    full jitter（AWS 经验值）比固定退避更稳：避免大量重试同时打到限流的后端。
    """
    return random.uniform(0, min(cap, base * (2 ** attempt)))


# ---------- token 硬预算 + 全链路 deadline ----------
@dataclass
class BudgetGuard:
    """单任务预算守卫：token 硬上限 + 全链路 wall-clock deadline。

    各阶段 _run_stage 结束后调用 add_usage 累计；流水线在每个阶段前 check()，
    返回非 None 即熔断原因——立即停止后续阶段、输出当前最优解（降级，不死循环）。
    用 time.monotonic() 计时，不受系统时钟跳变影响。
    """
    max_tokens: int
    deadline_at: float                       # 绝对截止时刻（monotonic 时钟）
    used_tokens: int = 0

    @classmethod
    def create(cls, max_tokens: int, max_seconds: int) -> "BudgetGuard":
        return cls(max_tokens=max_tokens,
                   deadline_at=time.monotonic() + max_seconds)

    def add_usage(self, total_tokens: int | None) -> None:
        if total_tokens and total_tokens > 0:
            self.used_tokens += total_tokens

    def check(self) -> str | None:
        """返回熔断原因字符串；None 表示仍在预算内可继续。"""
        if self.used_tokens > self.max_tokens:
            return f"TOKEN_BUDGET_EXCEEDED({self.used_tokens}/{self.max_tokens})"
        if time.monotonic() > self.deadline_at:
            return "DEADLINE_EXCEEDED"
        return None


# ---------- 熔断器 ----------
@dataclass
class CircuitBreaker:
    """连续失败熔断：累计失败达 threshold 即 open，触发降级（跳过阶段 / 回退单 Agent）。

    一次成功即复位（保守的即时恢复策略；如需更严谨可改为半开探测）。
    """
    threshold: int = 3
    fails: int = 0
    is_open: bool = False

    def record_fail(self) -> None:
        self.fails += 1
        if self.fails >= self.threshold:
            self.is_open = True

    def record_success(self) -> None:
        self.fails = 0
        self.is_open = False
