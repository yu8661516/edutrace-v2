"""遗忘机制：基于半衰期的掌握度衰减与复习风险。

半衰期随掌握度与成功复习次数增加：
  H = 5 + 10 * mastery + 3 * min(review_count, 5)   （天）
复习风险定义为“按当前半衰期估计已经衰减掉的掌握度比例”。
"""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from ..models import StudentState, utcnow
from ..utils import clamp

BASELINE = 0.05


def half_life_days(mastery: float, review_count: int = 0) -> float:
    return 5.0 + 10.0 * clamp(mastery) + 3.0 * min(int(review_count or 0), 5)


def days_between(t1: datetime, t2: datetime) -> float:
    if t1 is None or t2 is None:
        return 0.0
    return max(0.0, (t2 - t1).total_seconds() / 86400.0)


def decayed_mastery(mastery: float, days: float, review_count: int = 0) -> float:
    if days <= 0:
        return clamp(mastery)
    hl = half_life_days(mastery, review_count)
    value = BASELINE + (clamp(mastery) - BASELINE) * (0.5 ** (days / hl))
    return clamp(value)


def forgetting_risk(mastery: float, days: float, review_count: int = 0) -> float:
    """预期已遗忘的掌握度比例（0-1）。"""
    m = clamp(mastery)
    if m <= BASELINE or days <= 0:
        return 0.0
    hl = half_life_days(m, review_count)
    return clamp(m * (1.0 - 0.5 ** (days / hl)))


def decay_state(state: StudentState, now: Optional[datetime] = None) -> float:
    """就地应用时间衰减，返回衰减后的掌握度。"""
    now = now or utcnow()
    days = days_between(state.updated_at or now, now)
    new_mastery = decayed_mastery(state.mastery, days, state.review_count or 0)
    state.mastery = new_mastery
    return new_mastery
