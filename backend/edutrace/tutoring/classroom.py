"""课堂教学服务：把教学调度、资源生成、评价与长期记忆串联成完整闭环。"""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlalchemy.orm import Session

from ..assessment.evaluators import evaluate_assessment
from ..assessment.generator import assessment_admin_view, generate_assessment, public_question
from ..config import DIMENSION_ZH, LEVEL_DIMENSION, LEVEL_ZH, TASK_COMPLETED_THRESHOLD
from ..memory.engine import get_states_view, record_evidence, view_state
from ..memory.event_store import append_event
from ..memory.status import needs_consolidation, task_stage
from ..models import Assessment, Course, CourseTask, KnowledgeUnit, LearningEvent, MemoryClaim, utcnow
from ..utils import shorten
from .qa import answer_question
from .reading import build_reading_payload, explain_reading_text
from .scheduler import ACTION_ZH, next_recommendation, recommendation_for_task, task_summary
from .teaching import generate_material


def _get_task(session: Session, course: Course, task_id: int) -> CourseTask:
    task = session.get(CourseTask, task_id)
    if task is None or task.course_id != course.id:
        raise ValueError("教学任务不存在")
    return task


def _get_unit(session: Session, task: CourseTask) -> KnowledgeUnit:
    unit = session.get(KnowledgeUnit, task.unit_id)
    if unit is None:
        raise ValueError("知识单元不存在")
    return unit


def _ensure_in_progress(session: Session, course: Course, task: CourseTask, now: datetime, reason: str = "material_served") -> None:
    if task.status == "not_started":
        task.status = "in_progress"
        append_event(
            session, course.user_id, course.id, "task_started",
            payload={"task_id": task.id, "task_title": task.title, "reason": reason},
            task_id=task.id, unit_id=task.unit_id, created_at=now,
        )


def serve_material(session: Session, course: Course, task_id: int, action: Optional[str] = None, llm=None, now: Optional[datetime] = None) -> dict:
    now = now or utcnow()
    task = _get_task(session, course, task_id)
    unit = _get_unit(session, task)
    rec = recommendation_for_task(session, course, task, now)
    chosen_action = action or rec["action"]
    rationale = rec["rationale"] if chosen_action == rec["action"] else f"按照指定教学动作「{ACTION_ZH.get(chosen_action, chosen_action)}」生成材料。"
    state = rec["state"]
    if not action or chosen_action == rec["action"]:
        state = {**state}
    material = generate_material(session, course, task, unit, chosen_action, state, rationale=rationale, llm=llm)
    if task.status != "completed":
        _ensure_in_progress(session, course, task, now, reason="material_served")
    else:
        # 复习已完成任务：记录一次复习事件
        append_event(
            session, course.user_id, course.id, "review_served",
            payload={"task_id": task.id, "action": chosen_action},
            task_id=task.id, unit_id=task.unit_id, created_at=now,
        )
    material["task_status"] = task.status
    material["relevance"] = task.meta.get("relevance") if task.meta else None
    session.flush()
    return material


def serve_reading(session: Session, course: Course, task_id: int, now: Optional[datetime] = None) -> dict:
    """V2.3 学习入口：默认返回教材原文（全文段落）+ 离线辅助要点；不调用 LLM、不写材料缓存。"""
    now = now or utcnow()
    task = _get_task(session, course, task_id)
    unit = _get_unit(session, task)
    rec = recommendation_for_task(session, course, task, now)
    payload = build_reading_payload(session, unit, rec.get("state") or {})
    if task.status != "completed":
        _ensure_in_progress(session, course, task, now, reason="reading_served")
    payload["task"] = {
        "id": task.id,
        "title": task.title,
        "level": task.level,
        "level_zh": LEVEL_ZH.get(task.level, task.level),
        "estimated_minutes": task.estimated_minutes,
        "objectives": task.objectives or [],
        "unit_id": unit.id,
    }
    payload["task_status"] = task.status
    payload["action"] = rec["action"]
    payload["action_zh"] = ACTION_ZH.get(rec["action"], rec["action"])
    payload["rationale"] = rec["rationale"]
    payload["state"] = rec.get("state")
    payload["action_note"] = payload["supplements"].get("action_note")
    payload["relevance"] = task.meta.get("relevance") if task.meta else None
    session.flush()
    return payload


def explain_reading(
    session: Session,
    course: Course,
    task_id: int,
    *,
    mode: str = "simple",
    selection: Optional[str] = None,
    chunk_id: Optional[int] = None,
    paragraph_index: Optional[int] = None,
    llm=None,
    now: Optional[datetime] = None,
) -> dict:
    """V2.3 按需精讲：整节原文 / 某一段 / 选中文本；LLM 不可用时自动回退离线导读。"""
    now = now or utcnow()
    task = _get_task(session, course, task_id)
    unit = _get_unit(session, task)
    rec = recommendation_for_task(session, course, task, now)
    return explain_reading_text(
        session,
        course,
        task,
        unit,
        rec.get("state") or {},
        rec.get("rationale") or "",
        mode=mode,
        selection=selection,
        chunk_id=chunk_id,
        paragraph_index=paragraph_index,
        llm=llm,
    )


def create_question(session: Session, course: Course, task_id: int, llm=None, purpose: str = "practice", now: Optional[datetime] = None) -> dict:
    now = now or utcnow()
    task = _get_task(session, course, task_id)
    unit = _get_unit(session, task)
    assessment = generate_assessment(session, course, task, unit, purpose=purpose, llm=llm)
    if task.status != "completed":
        _ensure_in_progress(session, course, task, now, reason="question_generated")
    payload = public_question(assessment)
    payload["task_status"] = task.status
    session.flush()
    return payload


def submit_answer(
    session: Session,
    course: Course,
    task_id: int,
    question_id: int,
    response,
    llm=None,
    now: Optional[datetime] = None,
) -> dict:
    now = now or utcnow()
    task = _get_task(session, course, task_id)
    unit = _get_unit(session, task)
    assessment = session.get(Assessment, int(question_id))
    if assessment is None or assessment.course_id != course.id or assessment.task_id != task.id:
        raise ValueError("题目不存在或不属于该任务")

    evaluation = evaluate_assessment(assessment, response if isinstance(response, str) else str(response), llm)
    evidence_list = evaluation.get("knowledge_evidence") or []

    event = append_event(
        session, course.user_id, course.id, "answer_submitted",
        payload={
            "question_id": assessment.id,
            "task_id": task.id,
            "unit_id": unit.id,
            "question_type": assessment.question_type,
            "response": response,
            "score": evaluation["score"],
            "result": evaluation["result"],
            "grading_method": evaluation["grading_method"],
            "grading_confidence": evaluation["grading_confidence"],
            "evidence_strength": evaluation["evidence_strength"],
            "requires_review": evaluation["requires_review"],
        },
        task_id=task.id, unit_id=unit.id, created_at=now,
    )

    memory_results = []
    for ev in evidence_list:
        ev = dict(ev)
        ev["grading_confidence"] = evaluation["grading_confidence"]
        ev["result"] = evaluation["result"]
        mem = record_evidence(session, course.user_id, course.id, ev, event=event, now=now)
        st = mem["state"]
        claim = mem.get("claim")
        memory_results.append(
            {
                "unit_id": st.unit_id,
                "unit_title": mem["unit_title"],
                "dimension": st.dimension,
                "dimension_zh": DIMENSION_ZH.get(st.dimension, st.dimension),
                "change_kind": mem["change_kind"],
                "before": mem["before"],
                "after": mem["after"],
                "conflict_opened": mem["conflict_opened"],
                "conflict_resolved": mem["conflict_resolved"],
                "state": view_state(st, now),
                "claim": {
                    "id": claim.id,
                    "version": claim.version,
                    "status": claim.status,
                    "claim_text": claim.claim_text,
                    "mastery": claim.mastery,
                    "confidence": claim.confidence,
                }
                if claim is not None
                else None,
            }
        )

    # 任务状态判定
    completed_now = False
    reopened_now = False
    passed = evaluation["score"] >= TASK_COMPLETED_THRESHOLD and not evaluation.get("requires_review", False)
    if passed:
        if task.status != "completed":
            task.status = "completed"
            completed_now = True
            append_event(
                session, course.user_id, course.id, "task_completed",
                payload={
                    "task_id": task.id, "task_title": task.title, "unit_id": unit.id,
                    "score": evaluation["score"], "task_status": "completed",
                },
                task_id=task.id, unit_id=unit.id, created_at=now,
            )
    else:
        # 未达标 -> 进行中；若此前已完成（如间隔复习失败或诊断推翻旧判断），重新打开任务
        if task.status == "completed":
            reopened_now = True
            append_event(
                session, course.user_id, course.id, "task_reopened",
                payload={
                    "task_id": task.id, "task_title": task.title, "unit_id": unit.id,
                    "score": evaluation["score"], "reason": "证据显示尚未稳定掌握，需要重新学习",
                },
                task_id=task.id, unit_id=unit.id, created_at=now,
            )
        task.status = "in_progress"
    session.flush()

    # 清理内部字段
    clean_eval = {
        "score": evaluation["score"],
        "result": evaluation["result"],
        "evidence_strength": evaluation["evidence_strength"],
        "grading_method": evaluation["grading_method"],
        "grading_confidence": evaluation["grading_confidence"],
        "requires_review": evaluation["requires_review"],
        "feedback": evaluation["feedback"],
        "error_candidates": evaluation.get("error_candidates", []),
        "rubric_breakdown": evaluation.get("rubric_breakdown", []),
        "knowledge_evidence": [
            {k: v for k, v in ev.items() if not k.startswith("_")} for ev in (evaluation.get("knowledge_evidence") or [])
        ],
    }
    answer_view = assessment.answer or {}
    correct_answer = answer_view.get("text") or answer_view.get("key") or answer_view.get("accepted") or answer_view.get("value") or answer_view.get("reference")
    if isinstance(correct_answer, list):
        correct_answer = " / ".join(str(x) for x in correct_answer)

    nxt = next_recommendation(session, course, now)
    session.flush()
    return {
        "event_id": event.id,
        "task_id": task.id,
        "task_status": task.status,
        "task_completed_now": completed_now,
        "evaluation": clean_eval,
        "correct_answer": correct_answer,
        "explanation": (assessment.meta or {}).get("explanation", ""),
        "memory_updates": memory_results,
        "next": nxt,
    }


def learning_center(session: Session, course: Course, now: Optional[datetime] = None) -> dict:
    now = now or utcnow()
    tasks = session.query(CourseTask).filter(CourseTask.course_id == course.id).order_by(CourseTask.order_index).all()
    units = {u.id: u for u in session.query(KnowledgeUnit).filter(KnowledgeUnit.course_id == course.id).all()}
    states = get_states_view(session, course.user_id, course.id, now)
    total = len(tasks)
    completed = sum(1 for t in tasks if t.status == "completed")
    in_progress = sum(1 for t in tasks if t.status == "in_progress")
    studied_minutes = sum(t.estimated_minutes for t in tasks if t.status == "completed")
    total_minutes = sum(t.estimated_minutes for t in tasks) or 1
    from .scheduler import due_reviews, recent_interventions, weak_points

    weak = weak_points(session, course, now)
    due = due_reviews(session, course, now)
    nxt = next_recommendation(session, course, now)
    conflicts = []
    for uid, dims in states.items():
        for dim, st in dims.items():
            if st["conflict"] or st["needs_verification"]:
                conflicts.append(
                    {
                        "unit_id": uid,
                        "unit_title": units[uid].title if uid in units else f"单元#{uid}",
                        "dimension": dim,
                        "dimension_zh": st["dimension_zh"],
                        "mastery": st["mastery"],
                        "conflict": st["conflict"],
                        "needs_verification": st["needs_verification"],
                    }
                )
    interventions = [
        {
            "id": i.id, "action": i.action, "action_zh": ACTION_ZH.get(i.action, i.action),
            "task_id": i.task_id, "rationale": i.rationale, "created_at": i.created_at.isoformat() if i.created_at else None,
        }
        for i in recent_interventions(session, course.id, 10)
    ]
    recent_events = (
        session.query(LearningEvent)
        .filter_by(user_id=course.user_id, course_id=course.id)
        .order_by(LearningEvent.id.desc())
        .limit(12)
        .all()
    )
    return {
        "progress": {
            "total_tasks": total,
            "completed_tasks": completed,
            "in_progress_tasks": in_progress,
            "completion_rate": round(completed / total, 4) if total else 0.0,
            "studied_minutes": studied_minutes,
            "planned_minutes": total_minutes,
            "weak_count": len(weak),
            "due_review_count": len(due),
            "conflict_count": len(conflicts),
        },
        "next": nxt,
        "weak_points": weak[:8],
        "due_reviews": due[:8],
        "conflicts": conflicts,
        "tasks": [
            {
                **task_summary(t),
                "unit_state": states.get(t.unit_id, {}),
                "mastery_stage": task_stage(t.status, t.level, states.get(t.unit_id))[0],
                "mastery_stage_zh": task_stage(t.status, t.level, states.get(t.unit_id))[1],
                "consolidation": bool(t.status == "completed" and needs_consolidation(t.status, (states.get(t.unit_id) or {}).get(t.level))),
            }
            for t in tasks
        ],
        "recent_interventions": interventions,
        "recent_events": [
            {
                "id": e.id, "event_type": e.event_type, "task_id": e.task_id, "unit_id": e.unit_id,
                "payload": e.payload or {}, "created_at": e.created_at.isoformat() if e.created_at else None,
            }
            for e in recent_events
        ],
    }
