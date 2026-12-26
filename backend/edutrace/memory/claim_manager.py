"""记忆声明（Claim）管理：状态判断具有版本、证据引用与生命周期。

生命周期：active -> superseded / retracted / forgotten；冲突时新增 disputed 声明。
"""
from __future__ import annotations

from datetime import datetime
from typing import List, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from ..config import DIMENSION_ZH
from ..models import MemoryClaim, StudentState, utcnow
from ..utils import clamp


def mastery_label(mastery: float, confidence: float = 0.0) -> str:
    m = clamp(mastery)
    if m >= 0.82:
        text = "已较好掌握"
    elif m >= 0.62:
        text = "基本掌握"
    elif m >= 0.40:
        text = "初步理解但不稳定"
    elif m >= 0.22:
        text = "掌握较弱"
    else:
        text = "尚未掌握"
    if confidence < 0.35:
        text += "（证据不足）"
    return text


def claim_text(unit_title: str, dimension: str, mastery: float, confidence: float) -> str:
    dim_zh = DIMENSION_ZH.get(dimension, dimension)
    return f"「{unit_title}」的{dim_zh}维度：{mastery_label(mastery, confidence)}（掌握度 {mastery:.0%}，置信度 {confidence:.0%}）"


def next_version(session: Session, user_id: int, course_id: int, unit_id: int, dimension: str) -> int:
    val = (
        session.query(func.max(MemoryClaim.version))
        .filter(
            MemoryClaim.user_id == user_id,
            MemoryClaim.course_id == course_id,
            MemoryClaim.unit_id == unit_id,
            MemoryClaim.dimension == dimension,
        )
        .scalar()
    )
    return int(val or 0) + 1


def supersede_active(
    session: Session,
    user_id: int,
    course_id: int,
    unit_id: int,
    dimension: str,
    new_status: str = "superseded",
    now: Optional[datetime] = None,
) -> List[MemoryClaim]:
    now = now or utcnow()
    rows = (
        session.query(MemoryClaim)
        .filter(
            MemoryClaim.user_id == user_id,
            MemoryClaim.course_id == course_id,
            MemoryClaim.unit_id == unit_id,
            MemoryClaim.dimension == dimension,
            MemoryClaim.status == "active",
        )
        .all()
    )
    for r in rows:
        r.status = new_status
        r.updated_at = now
        meta = dict(r.meta or {})
        meta["closed_at"] = now.isoformat()
        r.meta = meta
    return rows


def mark_disputed(
    session: Session,
    user_id: int,
    course_id: int,
    unit_id: int,
    dimension: str,
    resolved_status: str,
    resolution: str,
    now: Optional[datetime] = None,
) -> List[MemoryClaim]:
    now = now or utcnow()
    rows = (
        session.query(MemoryClaim)
        .filter(
            MemoryClaim.user_id == user_id,
            MemoryClaim.course_id == course_id,
            MemoryClaim.unit_id == unit_id,
            MemoryClaim.dimension == dimension,
            MemoryClaim.status == "disputed",
        )
        .all()
    )
    for r in rows:
        r.status = resolved_status
        r.updated_at = now
        meta = dict(r.meta or {})
        meta["resolution"] = resolution
        meta["resolved_at"] = now.isoformat()
        r.meta = meta
    return rows


def create_claim(
    session: Session,
    user_id: int,
    course_id: int,
    unit_id: int,
    unit_title: str,
    dimension: str,
    state: StudentState,
    *,
    status: str = "active",
    evidence_event_ids: Optional[List[int]] = None,
    meta: Optional[dict] = None,
    supersede: bool = True,
    now: Optional[datetime] = None,
) -> MemoryClaim:
    now = now or utcnow()
    if status == "active" and supersede:
        supersede_active(session, user_id, course_id, unit_id, dimension, new_status="superseded", now=now)
    version = next_version(session, user_id, course_id, unit_id, dimension)
    claim = MemoryClaim(
        user_id=user_id,
        course_id=course_id,
        unit_id=unit_id,
        dimension=dimension,
        claim_text=claim_text(unit_title, dimension, state.mastery, state.confidence),
        mastery=round(clamp(state.mastery), 4),
        confidence=round(clamp(state.confidence), 4),
        status=status,
        evidence_event_ids=list(evidence_event_ids or [])[-50:],
        version=version,
        meta=meta or {},
        created_at=now,
        updated_at=now,
    )
    session.add(claim)
    session.flush()
    return claim
