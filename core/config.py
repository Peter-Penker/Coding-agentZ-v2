"""全局配置：模型 / 重试 / 超时 / 运行上下文。

关键设计：
- 统一基座模型 DeepSeek（OpenAI-Compatible 接口），通过 openai-agents SDK 的
  OpenAIChatCompletionsModel 接入，确保「控制变量」——所有 Subagent 同模型。
- MAX_REVIEW_RETRIES / STAGE_TIMEOUT_S 是「审查闭环」的容错上限，防死循环。
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any, Optional

from openai import AsyncOpenAI

try:
    from dotenv import load_dotenv
    load_dotenv()
except Exception:  # python-dotenv 缺失时不阻塞
    pass

# 关闭 openai-agents SDK 的云端 trace 上报（避免无关的 OpenAI 网络请求与噪声日志）
os.environ.setdefault("OPENAI_AGENTS_DISABLE_TRACING", "1")

# ---------- DeepSeek（OpenAI-Compatible）----------
DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY", "")
DEEPSEEK_BASE_URL = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com/v1")
# 最便宜的 DeepSeek 通用模型（DeepSeek-V3），支持 function calling。
DEEPSEEK_MODEL = os.getenv("DEEPSEEK_MODEL", "deepseek-chat")

# ---------- 多模型路由----------
# 按任务复杂度选轻/强模型。作为**隔离消融**——架构主对比仍固定单模型（控制变量），
# 路由单开 eval/eval_routing.py 对比「全强模型 vs 路由」的成本/延迟。
#
# 默认 MODEL_LIGHT == MODEL_STRONG == DEEPSEEK_MODEL（deepseek-chat）：
# 这是**有意的控制变量基线**——架构主对比（单 vs 多 Agent）时所有 Subagent 同模型，
# 唯一变量是架构本身。只有跑路由消融时才把 MODEL_STRONG 设成更强的模型（如
# deepseek-reasoner），让 route_model 在复杂任务切强模型、简单任务用轻模型，从而测出
# 成本/延迟收益。is_routing_active() 据此判断路由臂是否有意义。
MODEL_LIGHT = os.getenv("MODEL_LIGHT", DEEPSEEK_MODEL)
MODEL_STRONG = os.getenv("MODEL_STRONG", DEEPSEEK_MODEL)


def is_routing_active() -> bool:
    """路由是否真正生效（轻/强配置了不同模型）。

    默认控制变量基线下返回 False（两模型相同，路由等价于固定单模型）；
    跑路由消融前需在 .env 把 MODEL_STRONG 设成更强模型使其返回 True。
    """
    return MODEL_LIGHT != MODEL_STRONG

# ---------- 容错上限（可靠性） ----------
MAX_REVIEW_RETRIES = int(os.getenv("MAX_REVIEW_RETRIES", "3"))   # Reviewer 打回后最多重做次数
STAGE_TIMEOUT_S = int(os.getenv("STAGE_TIMEOUT_S", "300"))       # 单个 Subagent 超时（秒）
MAX_AGENT_STEPS = int(os.getenv("MAX_AGENT_STEPS", "20"))        # 单个 Subagent 内部循环上限
# 测试驱动闭环：Tester 判失败后，按调用栈根因反馈 Coder 定向修复再重测的最多次数
# （首测 + 本轮重试次数）。
MAX_TEST_RETRIES = int(os.getenv("MAX_TEST_RETRIES", "2"))

# ---------- 可靠性：单任务 token 硬预算 + 全链路 deadline + 熔断 ----------
# 防 runaway / 成本失控：流水线累计 token 超 MAX_TASK_TOKENS 或 wall-clock 超
# MAX_TASK_SECONDS 即熔断，输出当前最优解（降级）；连续失败达阈值熔断该阶段。
MAX_TASK_TOKENS = int(os.getenv("MAX_TASK_TOKENS", "500000"))            # 单任务 token 硬上限（Explorer 子上下文探索常 100-300k，留余量让完整闭环跑完）
MAX_TASK_SECONDS = int(os.getenv("MAX_TASK_SECONDS", "1500"))            # 全链路 deadline（秒）
CIRCUIT_FAIL_THRESHOLD = int(os.getenv("CIRCUIT_FAIL_THRESHOLD", "3"))   # 熔断：连续失败次数

# ---------- 路径 ----------
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPOS_DIR = os.path.join(PROJECT_ROOT, "repos")
TRACES_DIR = os.path.join(PROJECT_ROOT, "traces")
RESULTS_DIR = os.path.join(PROJECT_ROOT, "results")
for _d in (REPOS_DIR, TRACES_DIR, RESULTS_DIR):
    os.makedirs(_d, exist_ok=True)


@dataclass
class RunContext:
    """单次任务运行上下文：绑定被测代码库与实例元信息。

    工具函数（function_tool）通过闭包捕获本对象，从而把 Subagent 的工具调用
    限定在「本次任务的代码库」范围内，避免越权读写其它路径。
    """
    repo_path: str
    instance_id: str = ""
    problem_statement: str = ""
    fail_to_pass: list[str] = field(default_factory=list)
    pass_to_pass: list[str] = field(default_factory=list)
    base_commit: str = ""
    extra: dict[str, Any] = field(default_factory=dict)


# ---------- 模型工厂：所有 Agent 共享同一个 AsyncOpenAI client ----------
_shared_client: Optional[AsyncOpenAI] = None


def _get_client() -> AsyncOpenAI:
    global _shared_client
    if _shared_client is None:
        if not DEEPSEEK_API_KEY:
            raise RuntimeError("DEEPSEEK_API_KEY 未配置，请检查 .env")
        _shared_client = AsyncOpenAI(base_url=DEEPSEEK_BASE_URL, api_key=DEEPSEEK_API_KEY)
    return _shared_client


def get_model(model_name: Optional[str] = None):
    """返回一个 openai-agents 可用的模型对象，指向 DeepSeek。"""
    from agents.models.openai_chatcompletions import OpenAIChatCompletionsModel
    return OpenAIChatCompletionsModel(
        model=model_name or DEEPSEEK_MODEL,
        openai_client=_get_client(),
    )


def route_model(n_files: int = 0, n_fail_tests: int = 0) -> str:
    """任务级路由：改动文件多 / 失败测试多 → 强模型，否则轻模型。

    复杂度 = 文件数*2 + 失败测试数；阈值 3（即 ≥2 文件或 ≥3 测试走强模型）。
    作为隔离消融使用，不混入架构主对比（主对比固定单模型控制变量）。
    """
    complexity = n_files * 2 + n_fail_tests
    return MODEL_STRONG if complexity >= 3 else MODEL_LIGHT


# ---------- 角色级多模型路由----------
# 与 route_model（任务级复杂度路由）互补：本策略按 Subagent 职责固定模型档位——
# 机械活（定位/测试/汇总）用轻模型，需推理（补丁实现/对抗审查）用强模型。
# 控制变量基线下 MODEL_LIGHT==MODEL_STRONG，等价固定单模型；做路由消融时设不同模型即生效。
ROLE_MODEL_POLICY: dict[str, str] = {
    "explorer": "light",      # grep/read 定位，机械
    "tester": "light",        # 运行测试+判定，机械
    "orchestrator": "light",  # 汇总各 Subagent 结论，机械
    "coder": "strong",        # 写最小补丁，需推理
    "reviewer": "strong",     # 对抗审查，需推理
}


def model_for_role(role: str) -> str:
    """角色级路由：按 Subagent 职责返回模型名（light/strong → MODEL_LIGHT/MODEL_STRONG）。"""
    return MODEL_STRONG if ROLE_MODEL_POLICY.get(role) == "strong" else MODEL_LIGHT
