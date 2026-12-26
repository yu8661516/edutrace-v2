"""跨课程记忆迁移。

规则（保守）：
  - 新课程单元与旧课程单元规范名称完全一致，且课程目标深度一致 -> 继承已有状态与证据；
  - 名称一致但目标深度不同 -> 仅作为参考，降低置信度并触发诊断性验证；
  - 仅名称相似、语义关系不明确 -> 不迁移，重新建立状态。
"""
from __future__ import annotations

from datetime import datetime
from typing import Dict, List

from sqlalchemy.orm import Session

from ..models import Course, KnowledgeUnit, LearningEvent, StudentState, utcnow
from ..utils import clamp, name_similarity, normalize_name, token_set
from .claim_manager import create_claim
from .event_store import append_event
from .forgetting import days_between, decayed_mastery

_DEPTH_MAP = {
    "understand": "understand", "理解": "understand", "basic": "understand", "概念": "understand",
    "apply": "apply", "应用": "apply", "standard": "apply", "实践": "apply",
    "analyze": "analyze", "分析": "analyze", "master": "analyze", "深入": "analyze", "迁移": "analyze",
}


def _desc_overlap(a: str, b: str) -> Optional[float]:
    """两个单元描述的词项覆盖率（交集 / 较小集合）；任一为空则无法判断，返回 None。"""
    ta, tb = token_set(a or ""), token_set(b or "")
    if not ta or not tb:
        return None
    return len(ta & tb) / max(1, min(len(ta), len(tb)))


def _norm_depth(depth: str) -> str:
    return _DEPTH_MAP.get((depth or "apply").lower().strip(), "apply")


def migrate_prior_knowledge(session: Session, user_id: int, new_course: Course, now: datetime | None = None) -> dict:
    now = now or utcnow()
    report = {"inherited": [], "diagnostic_required": [], "skipped": []}
    new_units = session.query(KnowledgeUnit).filter(KnowledgeUnit.course_id == new_course.id).order_by(KnowledgeUnit.id).all()
    prior_courses = (
        session.query(Course)
        .filter(Course.user_id == user_id, Course.id != new_course.id, Course.status == "ready")
        .order_by(Course.created_at.desc())
        .all()
    )
    if not prior_courses or not new_units:
        return report

    new_depth = _norm_depth(new_course.depth)
    prior_data = []  # (course, units, states_by_unit)
    for pc in prior_courses:
        p_units = session.query(KnowledgeUnit).filter(KnowledgeUnit.course_id == pc.id).all()
        p_states = (
            session.query(StudentState)
            .filter(StudentState.user_id == user_id, StudentState.course_id == pc.id)
            .all()
        )
        st_by_unit: Dict[int, List[StudentState]] = {}
        for st in p_states:
            st_by_unit.setdefault(st.unit_id, []).append(st)
        prior_data.append((pc, p_units, st_by_unit))

    for nu in new_units:
        nkey = normalize_name(nu.canonical_name or nu.title)
        exact_matches = []  # (course, unit, states, same_depth)
        similar = []
        incompatible = []  # 同名但描述语义差异较大：疑似同名异义，不做记忆迁移
        for pc, p_units, st_by_unit in prior_data:
            for pu in p_units:
                pkey = normalize_name(pu.canonical_name or pu.title)
                if pkey == nkey and st_by_unit.get(pu.id):
                    overlap = _desc_overlap(nu.description, pu.description)
                    if overlap is not None and overlap < 0.10:
                        incompatible.append((pc, pu, overlap))
                        continue
                    exact_matches.append((pc, pu, st_by_unit[pu.id], _norm_depth(pc.depth) == new_depth))
                elif pkey != nkey and name_similarity(nkey, pkey) >= 0.85 and st_by_unit.get(pu.id):
                    similar.append((pc, pu))
        if not exact_matches:
            if incompatible:
                pc, pu, overlap = incompatible[0]
                report["skipped"].append(
                    {"unit_id": nu.id, "title": nu.title, "candidate_course_id": pc.id, "candidate_title": pu.title,
                     "reason": f"名称相同但内容描述语义差异较大（词项覆盖 {overlap:.2f}），疑似同名异义，未迁移记忆"}
                )
            elif similar:
                pc, pu = similar[0]
                report["skipped"].append(
                    {"unit_id": nu.id, "title": nu.title, "candidate_course_id": pc.id, "candidate_title": pu.title,
                     "reason": "仅名称相似，语义关系不明确，未迁移记忆"}
                )
            continue

        # 优先同深度（目标一致），其次最近课程
        exact_matches.sort(key=lambda x: (not x[3], -(x[0].updated_at or x[0].created_at or now).timestamp()))
        matched_course, old_unit, old_states, same_depth = exact_matches[0]
        old_by_dim = {s.dimension: s for s in old_states}

        if same_depth:
            inherited_dims = []
            for dim, old in old_by_dim.items():
                days = days_between(old.updated_at or now, now)
                mastery = decayed_mastery(old.mastery, days, old.review_count or 0)
                meta = dict(old.meta or {})
                new_meta = {
                    "migrated_from": {
                        "course_id": matched_course.id,
                        "unit_id": old_unit.id,
                        "dimension": dim,
                        "migrated_at": now.isoformat(),
                    },
                    "evidence_event_ids": list(meta.get("evidence_event_ids", []) or []),
                }
                state = StudentState(
                    user_id=user_id,
                    course_id=new_course.id,
                    unit_id=nu.id,
                    dimension=dim,
                    mastery=clamp(mastery),
                    confidence=clamp((old.confidence or 0.0) * 0.9),
                    evidence_count=old.evidence_count or 1,
                    conflict=False,
                    conflict_direction="",
                    needs_verification=False,
                    last_evidence_score=old.last_evidence_score,
                    review_count=old.review_count or 0,
                    meta=new_meta,
                    updated_at=now,
                )
                session.add(state)
                session.flush()
                create_claim(
                    session, user_id, new_course.id, nu.id, nu.title, dim, state,
                    status="active",
                    evidence_event_ids=new_meta["evidence_event_ids"],
                    meta={"kind": "migrated", "source_course_id": matched_course.id, "source_unit_id": old_unit.id},
                    now=now,
                )
                inherited_dims.append(dim)
            append_event(
                session, user_id, new_course.id, "memory_migrated",
                payload={
                    "unit_id": nu.id, "unit_title": nu.title, "source_course_id": matched_course.id,
                    "source_course_title": matched_course.title, "source_unit_title": old_unit.title,
                    "dimensions": inherited_dims, "mode": "inherited",
                },
                unit_id=nu.id, created_at=now,
            )
            report["inherited"].append(
                {"unit_id": nu.id, "title": nu.title, "source_course_id": matched_course.id,
                 "source_course_title": matched_course.title, "dimensions": inherited_dims}
            )
        else:
            # 深度/目标不同：作为参考，低置信度，等待诊断
            diagnostic_dims = []
            for dim, old in old_by_dim.items():
                days = days_between(old.updated_at or now, now)
                mastery = decayed_mastery(old.mastery, days, old.review_count or 0)
                state = StudentState(
                    user_id=user_id,
                    course_id=new_course.id,
                    unit_id=nu.id,
                    dimension=dim,
                    mastery=clamp(mastery),
                    confidence=0.2,
                    evidence_count=0,
                    conflict=False,
                    conflict_direction="",
                    needs_verification=True,
                    last_evidence_score=None,
                    review_count=0,
                    meta={
                        "migrated_reference": {
                            "course_id": matched_course.id,
                            "unit_id": old_unit.id,
                            "old_depth": _norm_depth(matched_course.depth),
                            "new_depth": new_depth,
                        },
                        "evidence_event_ids": [],
                    },
                    updated_at=now,
                )
                session.add(state)
                session.flush()
                create_claim(
                    session, user_id, new_course.id, nu.id, nu.title, dim, state,
                    status="active",
                    evidence_event_ids=[],
                    meta={
                        "kind": "migration_reference",
                        "source_course_id": matched_course.id,
                        "note": "目标深度不同，旧状态仅作参考，需诊断性验证",
                    },
                    now=now,
                )
                diagnostic_dims.append(dim)
            append_event(
                session, user_id, new_course.id, "memory_migrated",
                payload={
                    "unit_id": nu.id, "unit_title": nu.title, "source_course_id": matched_course.id,
                    "source_course_title": matched_course.title, "dimensions": diagnostic_dims,
                    "mode": "diagnostic_reference",
                },
                unit_id=nu.id, created_at=now,
            )
            report["diagnostic_required"].append(
                {"unit_id": nu.id, "title": nu.title, "source_course_id": matched_course.id,
                 "source_course_title": matched_course.title, "dimensions": diagnostic_dims}
            )
    session.flush()
    return report
