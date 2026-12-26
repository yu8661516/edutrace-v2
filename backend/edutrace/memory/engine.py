"""学生长期记忆引擎。

  - 学习证据 -> 知识状态（BKT 证据加权更新）
  - 状态变化 -> 记忆声明（Claim 版本化、冲突声明、生命周期）
  - 冲突检测与二次确认 / 证伪
  - 人工修正与遗忘
  - 读取时按半衰期计算衰减后的掌握度与复习风险

所有结论都可由 learning_events 追溯。
"""
from __future__ import annotations

from datetime import datetime
from typing import Dict, List, Optional

from sqlalchemy.orm import Session

from ..config import (
    DIMENSION_ZH,
    LOW_TO_HIGH_MIN_PRIOR_EVIDENCE,
    REVIEW_MIN_INTERVAL_DAYS,
)
from ..models import KnowledgeUnit, LearningEvent, MemoryClaim, StudentState, utcnow
from ..utils import clamp
from .claim_manager import claim_text, create_claim, mark_disputed, supersede_active
from .event_store import append_event
from .forgetting import days_between, decayed_mastery, forgetting_risk, half_life_days
from .knowledge_tracing import PRIOR_MASTERY, bkt_update, update_confidence


def _unit_title(session: Session, unit_id: int) -> str:
    unit = session.get(KnowledgeUnit, unit_id)
    return unit.title if unit else f"单元#{unit_id}"


def _evidence_ids(state: StudentState, new_event_id: Optional[int] = None) -> List[int]:
    meta = dict(state.meta or {})
    ids = list(meta.get("evidence_event_ids", []) or [])
    if new_event_id is not None and new_event_id not in ids:
        ids.append(new_event_id)
    return ids[-50:]


def record_evidence(
    session: Session,
    user_id: int,
    course_id: int,
    evidence: dict,
    event: Optional[LearningEvent] = None,
    now: Optional[datetime] = None,
) -> dict:
    """根据一条学习证据更新 (知识单元, 能力维度) 状态与记忆声明。

    evidence 需包含: unit_id, dimension, score(0-1), evidence_strength(0-1),
    可选 grading_confidence(0-1), result, error_candidates。
    """
    now = now or (event.created_at if event is not None else utcnow())
    unit_id = int(evidence["unit_id"])
    dimension = evidence.get("dimension") or "understand"
    score = clamp(float(evidence.get("score", 0.0)))
    strength = clamp(float(evidence.get("evidence_strength", 0.5)))
    gc = clamp(float(evidence.get("grading_confidence", 1.0)))
    reliability = clamp(strength * gc)
    result_label = evidence.get("result") or ("correct" if score >= 0.75 else "partial" if score >= 0.35 else "incorrect")
    title = _unit_title(session, unit_id)

    state = (
        session.query(StudentState)
        .filter(
            StudentState.user_id == user_id,
            StudentState.course_id == course_id,
            StudentState.unit_id == unit_id,
            StudentState.dimension == dimension,
        )
        .first()
    )
    if state is None:
        state = StudentState(
            user_id=user_id,
            course_id=course_id,
            unit_id=unit_id,
            dimension=dimension,
            mastery=PRIOR_MASTERY,
            confidence=0.0,
            evidence_count=0,
            meta={"evidence_event_ids": []},
            updated_at=now,
        )
        session.add(state)
        session.flush()

    # 读取前先应用时间衰减
    elapsed_days = days_between(state.updated_at or now, now)
    if elapsed_days > 0:
        state.mastery = decayed_mastery(state.mastery, elapsed_days, state.review_count or 0)
    if (state.evidence_count or 0) > 0:
        # 只有「间隔足够长（≥0.5 天）且表现达标（score ≥ 0.70）」的作答才计为有效间隔复习，
        # 用于延长后续半衰期；同一天反复刷题或答错不计入复习次数。
        if elapsed_days >= REVIEW_MIN_INTERVAL_DAYS and score >= 0.70:
            state.review_count = (state.review_count or 0) + 1

    before = {"mastery": round(state.mastery, 4), "confidence": round(state.confidence or 0.0, 4)}
    evidence_ids = _evidence_ids(state, event.id if event is not None else None)
    meta = dict(state.meta or {})
    meta["evidence_event_ids"] = evidence_ids
    meta["last_result"] = result_label
    meta["last_score"] = score
    event_payload = {
        "unit_id": unit_id,
        "unit_title": title,
        "dimension": dimension,
        "dimension_zh": DIMENSION_ZH.get(dimension, dimension),
        "score": round(score, 4),
        "result": result_label,
        "evidence_strength": round(strength, 4),
        "grading_confidence": round(gc, 4),
        "reliability": round(reliability, 4),
    }
    actions: List[LearningEvent] = []
    result_kind = "updated"
    claim: Optional[MemoryClaim] = None

    # ---------- 情况 A：当前状态处于冲突待验证 ----------
    if state.conflict:
        direction = state.conflict_direction or "high_to_low"
        matches_new = (direction == "high_to_low" and score <= 0.35) or (direction == "low_to_high" and score >= 0.75)
        matches_old = (direction == "high_to_low" and score >= 0.70) or (direction == "low_to_high" and score <= 0.35)
        if matches_new:
            state.mastery = bkt_update(state.mastery, score, reliability)
            state.confidence = update_confidence(state.confidence, reliability, strength)
            state.evidence_count = (state.evidence_count or 0) + 1
            state.conflict = False
            state.conflict_direction = ""
            state.needs_verification = False
            mark_disputed(session, user_id, course_id, unit_id, dimension, "superseded", "confirmed_new_state", now)
            claim = create_claim(
                session, user_id, course_id, unit_id, title, dimension, state,
                status="active", evidence_event_ids=evidence_ids,
                meta={"kind": "conflict_resolved", "resolution": "confirmed_new_state"}, now=now,
            )
            resolved_ev = append_event(
                session, user_id, course_id, "memory_conflict_resolved",
                payload={**event_payload, "resolution": "confirmed_new_state", "claim_id": claim.id,
                         "mastery_before": before["mastery"], "mastery_after": round(state.mastery, 4)},
                unit_id=unit_id, created_at=now,
            )
            actions.append(resolved_ev)
            result_kind = "conflict_confirmed"
        elif matches_old:
            state.mastery = bkt_update(state.mastery, score, reliability)
            state.confidence = update_confidence(state.confidence, reliability, strength)
            state.evidence_count = (state.evidence_count or 0) + 1
            state.conflict = False
            state.conflict_direction = ""
            state.needs_verification = False
            mark_disputed(session, user_id, course_id, unit_id, dimension, "retracted", "false_alarm", now)
            claim = create_claim(
                session, user_id, course_id, unit_id, title, dimension, state,
                status="active", evidence_event_ids=evidence_ids,
                meta={"kind": "conflict_resolved", "resolution": "false_alarm"}, now=now,
            )
            resolved_ev = append_event(
                session, user_id, course_id, "memory_conflict_resolved",
                payload={**event_payload, "resolution": "false_alarm", "claim_id": claim.id,
                         "mastery_before": before["mastery"], "mastery_after": round(state.mastery, 4)},
                unit_id=unit_id, created_at=now,
            )
            actions.append(resolved_ev)
            result_kind = "conflict_false_alarm"
        else:
            # 与冲突方向无关的新证据：轻微更新，但仍保持待验证
            state.mastery = clamp(state.mastery + 0.15 * reliability * (score - state.mastery))
            state.confidence = clamp(state.confidence * 0.95)
            state.evidence_count = (state.evidence_count or 0) + 1
            result_kind = "conflict_pending"

    else:
        contradiction = (
            (state.evidence_count or 0) > 0
            and not state.needs_verification
            and reliability >= 0.42
            and (
                (state.mastery >= 0.50 and score <= 0.25)
                or (
                    state.mastery <= 0.38
                    and score >= 0.85
                    and (state.evidence_count or 0) >= LOW_TO_HIGH_MIN_PRIOR_EVIDENCE
                )
            )
        )
        if contradiction:
            direction = "high_to_low" if state.mastery >= 0.50 else "low_to_high"
            previous_mastery = state.mastery
            state.conflict = True
            state.conflict_direction = direction
            state.needs_verification = True
            # 不立即推翻原有判断，仅做保守调整并降低置信度
            state.mastery = bkt_update(state.mastery, score, reliability * 0.25)
            state.confidence = clamp((state.confidence or 0.0) * 0.6)
            state.evidence_count = (state.evidence_count or 0) + 1
            meta["pending_conflict"] = {"direction": direction, "previous_mastery": previous_mastery, "score": score}
            claim = create_claim(
                session, user_id, course_id, unit_id, title, dimension, state,
                status="disputed", evidence_event_ids=evidence_ids, supersede=False,
                meta={
                    "kind": "conflict",
                    "direction": direction,
                    "previous_mastery": round(previous_mastery, 4),
                    "contradicting_score": score,
                    "previous_claim": claim_text(title, dimension, previous_mastery, before["confidence"]),
                },
                now=now,
            )
            conflict_ev = append_event(
                session, user_id, course_id, "memory_conflict",
                payload={**event_payload, "direction": direction, "previous_mastery": round(previous_mastery, 4),
                         "disputed_claim_id": claim.id},
                unit_id=unit_id, created_at=now,
            )
            actions.append(conflict_ev)
            result_kind = "conflict_opened"
        else:
            state.mastery = bkt_update(state.mastery, score, reliability)
            state.confidence = update_confidence(state.confidence, reliability, strength)
            state.evidence_count = (state.evidence_count or 0) + 1
            state.conflict = False
            state.conflict_direction = ""
            state.needs_verification = False
            claim = create_claim(
                session, user_id, course_id, unit_id, title, dimension, state,
                status="active", evidence_event_ids=evidence_ids,
                meta={"kind": "evidence_update"}, now=now,
            )

    state.last_evidence_score = score
    state.updated_at = now
    meta.setdefault("evidence_event_ids", evidence_ids)
    meta["evidence_event_ids"] = evidence_ids
    state.meta = meta
    session.flush()

    updated_ev = append_event(
        session, user_id, course_id, "memory_updated",
        payload={
            **event_payload,
            "before": before,
            "after": {"mastery": round(state.mastery, 4), "confidence": round(state.confidence or 0.0, 4)},
            "claim_id": claim.id if claim is not None else None,
            "claim_status": claim.status if claim is not None else None,
            "change_kind": result_kind,
            "conflict": bool(state.conflict),
        },
        unit_id=unit_id, created_at=now,
    )
    actions.append(updated_ev)
    # 供调用方记录到学习事件时间线
    evidence.setdefault("_memory_events", []).extend(actions)

    return {
        "state": state,
        "claim": claim,
        "events": actions,
        "change_kind": result_kind,
        "conflict_opened": result_kind == "conflict_opened",
        "conflict_resolved": result_kind in {"conflict_confirmed", "conflict_false_alarm"},
        "before": before,
        "after": {"mastery": round(state.mastery, 4), "confidence": round(state.confidence or 0.0, 4)},
        "unit_title": title,
        "dimension": dimension,
    }


def correct_state(
    session: Session,
    user_id: int,
    course_id: int,
    unit_id: int,
    dimension: str,
    mastery: float,
    reason: str,
    now: Optional[datetime] = None,
    source: str = "teacher",
) -> dict:
    """人工修正知识状态：追加修正事件并生成新版本声明。"""
    now = now or utcnow()
    title = _unit_title(session, unit_id)
    state = (
        session.query(StudentState)
        .filter(
            StudentState.user_id == user_id,
            StudentState.course_id == course_id,
            StudentState.unit_id == unit_id,
            StudentState.dimension == dimension,
        )
        .first()
    )
    if state is None:
        state = StudentState(
            user_id=user_id, course_id=course_id, unit_id=unit_id, dimension=dimension,
            mastery=PRIOR_MASTERY, confidence=0.0, evidence_count=0, meta={}, updated_at=now,
        )
        session.add(state)
        session.flush()
    source = (source or "teacher").lower().strip()
    confidence = 0.98 if source == "teacher" else 0.72
    before = {"mastery": round(state.mastery, 4), "confidence": round(state.confidence or 0.0, 4)}
    correction_ev = append_event(
        session, user_id, course_id, "memory_corrected",
        payload={"unit_id": unit_id, "unit_title": title, "dimension": dimension, "mastery": round(clamp(mastery), 4),
                 "confidence": confidence, "source": source, "reason": reason, "before": before},
        unit_id=unit_id, created_at=now,
    )
    evidence_ids = _evidence_ids(state, correction_ev.id)
    state.mastery = clamp(float(mastery))
    state.confidence = confidence
    state.conflict = False
    state.conflict_direction = ""
    state.needs_verification = False
    state.evidence_count = max(1, state.evidence_count or 0)
    state.last_evidence_score = clamp(float(mastery))
    state.updated_at = now
    meta = dict(state.meta or {})
    meta["evidence_event_ids"] = evidence_ids
    meta["corrected"] = True
    meta["correction_reason"] = reason
    meta["correction_source"] = source
    state.meta = meta
    mark_disputed(session, user_id, course_id, unit_id, dimension, "superseded", "manual_correction", now)
    claim = create_claim(
        session, user_id, course_id, unit_id, title, dimension, state,
        status="active", evidence_event_ids=evidence_ids,
        meta={"kind": "manual_correction", "reason": reason, "source": source,
              "corrected_from": before["mastery"], "confidence_policy": confidence}, now=now,
    )
    session.flush()
    return {"state": state, "claim": claim, "event": correction_ev}


def forget_state(
    session: Session,
    user_id: int,
    course_id: int,
    unit_id: int,
    dimension: Optional[str] = None,
    now: Optional[datetime] = None,
) -> dict:
    """遗忘/删除某单元（或某维度）的知识状态与声明，保留操作事件。"""
    now = now or utcnow()
    q = session.query(StudentState).filter(
        StudentState.user_id == user_id,
        StudentState.course_id == course_id,
        StudentState.unit_id == unit_id,
    )
    if dimension:
        q = q.filter(StudentState.dimension == dimension)
    states = q.all()
    removed = []
    for st in states:
        removed.append({"dimension": st.dimension, "mastery": round(st.mastery, 4)})
        session.delete(st)
    cq = session.query(MemoryClaim).filter(
        MemoryClaim.user_id == user_id,
        MemoryClaim.course_id == course_id,
        MemoryClaim.unit_id == unit_id,
    )
    if dimension:
        cq = cq.filter(MemoryClaim.dimension == dimension)
    for c in cq.all():
        c.status = "forgotten"
        c.updated_at = now
        meta = dict(c.meta or {})
        meta["forgotten_at"] = now.isoformat()
        c.meta = meta
    ev = append_event(
        session, user_id, course_id, "memory_forgotten",
        payload={"unit_id": unit_id, "dimension": dimension, "removed_states": removed},
        unit_id=unit_id, created_at=now,
    )
    session.flush()
    return {"removed": removed, "event": ev}


def view_state(state: StudentState, now: Optional[datetime] = None) -> dict:
    now = now or utcnow()
    days = days_between(state.updated_at or now, now)
    mastery_view = decayed_mastery(state.mastery, days, state.review_count or 0)
    risk = forgetting_risk(state.mastery, days, state.review_count or 0)
    return {
        "unit_id": state.unit_id,
        "dimension": state.dimension,
        "dimension_zh": DIMENSION_ZH.get(state.dimension, state.dimension),
        "mastery": round(mastery_view, 4),
        "mastery_at_update": round(state.mastery, 4),
        "confidence": round(state.confidence or 0.0, 4),
        "evidence_count": state.evidence_count or 0,
        "conflict": bool(state.conflict),
        "conflict_direction": state.conflict_direction or "",
        "needs_verification": bool(state.needs_verification),
        "last_evidence_score": state.last_evidence_score,
        "forgetting_risk": round(risk, 4),
        "half_life_days": round(half_life_days(state.mastery, state.review_count or 0), 2),
        "days_since_update": round(days, 2),
        "review_count": state.review_count or 0,
        "updated_at": state.updated_at.isoformat() if state.updated_at else None,
    }


def get_states_view(session: Session, user_id: int, course_id: int, now: Optional[datetime] = None) -> Dict[int, Dict[str, dict]]:
    now = now or utcnow()
    rows = (
        session.query(StudentState)
        .filter(StudentState.user_id == user_id, StudentState.course_id == course_id)
        .all()
    )
    out: Dict[int, Dict[str, dict]] = {}
    for st in rows:
        out.setdefault(st.unit_id, {})[st.dimension] = view_state(st, now)
    return out


def effective_state_for_level(states_for_unit: Dict[str, dict], level: str) -> Optional[dict]:
    """任务层级对应的状态：若精确维度缺失，可参考较低维度作为先验。"""
    dim = {"understand": "understand", "apply": "apply", "analyze": "analyze"}.get(level, "understand")
    if dim in states_for_unit:
        return states_for_unit[dim]
    return None
