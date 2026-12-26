"""学习状态语义：区分「已学习 / 已通过 / 已掌握」，并标记「已通过但未掌握（需巩固）」。

背景：任务通过（completed）只代表当前阶段的练习/评价通过一次，并不等于知识已经稳定掌握
（例如一次高可信答对后掌握度可能只有 0.25）。因此：
  - 已学习（learning）：任务已开始或有学习证据但尚未通过；
  - 已通过（passed）：任务通过且掌握度不低于巩固阈值（CONSOLIDATION_THRESHOLD）；
  - 已通过（待巩固）（passed_low）：任务虽通过，但掌握度仍低于巩固阈值，调度器会优先安排巩固；
  - 已掌握（mastered）：任务通过且满足“掌握标准”（掌握度≥0.80、置信度≥0.60、证据数≥2、无冲突/待验证）；
  - 待诊断（needs_diagnosis）：状态存在冲突或迁移待验证。
"""
from __future__ import annotations

from typing import Dict, Optional, Tuple

from ..config import (
    CONSOLIDATION_THRESHOLD,
    LEVEL_DIMENSION,
    MASTERY_READY_CONFIDENCE,
    MASTERY_READY_MIN_EVIDENCE,
    MASTERY_READY_THRESHOLD,
)

STAGE_ZH: Dict[str, str] = {
    "not_started": "未开始",
    "learning": "已学习（进行中）",
    "passed_low": "已通过（待巩固）",
    "passed": "已通过",
    "mastered": "已掌握",
    "needs_diagnosis": "待诊断",
}


def stage_zh(stage: Optional[str]) -> str:
    return STAGE_ZH.get(stage or "not_started", stage or "未开始")


def is_mastered_state(state: Optional[dict]) -> bool:
    """是否达到「已掌握」标准（独立、充分且一致的学习证据）。"""
    if not state:
        return False
    if state.get("conflict") or state.get("needs_verification"):
        return False
    m = state.get("mastery_at_update")
    if m is None:
        m = state.get("mastery", 0.0)
    return (
        int(state.get("evidence_count") or 0) >= MASTERY_READY_MIN_EVIDENCE
        and float(m or 0.0) >= MASTERY_READY_THRESHOLD
        and float(state.get("confidence") or 0.0) >= MASTERY_READY_CONFIDENCE
    )


def learning_stage(task_status: Optional[str], state: Optional[dict]) -> str:
    """返回任务在某能力维度上的学习阶段：
    not_started / learning / passed_low / passed / mastered / needs_diagnosis。
    """
    state = state or {}
    evidence_count = int(state.get("evidence_count") or 0)
    conflict = bool(state.get("conflict"))
    nv = bool(state.get("needs_verification"))
    m = state.get("mastery_at_update")
    if m is None:
        m = state.get("mastery", 0.0)
    m = float(m or 0.0)
    if task_status == "completed":
        if conflict or nv:
            return "needs_diagnosis"
        if is_mastered_state(state):
            return "mastered"
        if evidence_count > 0 and m < CONSOLIDATION_THRESHOLD:
            return "passed_low"
        return "passed"
    if task_status == "in_progress":
        return "learning"
    if evidence_count > 0:
        return "learning"
    return "not_started"


def needs_consolidation(task_status: Optional[str], state: Optional[dict]) -> bool:
    """已通过但掌握度不足：需要先巩固，而不是直接推进到依赖它的后续内容。"""
    return learning_stage(task_status, state) == "passed_low"


def task_stage(task_status: Optional[str], level: Optional[str], unit_states: Optional[dict]) -> Tuple[str, str]:
    """根据任务层级对应的维度状态返回 (stage, 中文标签)。"""
    dim = LEVEL_DIMENSION.get(level or "understand", "understand")
    state = (unit_states or {}).get(dim) if isinstance(unit_states, dict) else None
    stage = learning_stage(task_status, state)
    return stage, stage_zh(stage)
