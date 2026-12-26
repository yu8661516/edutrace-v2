"""API 序列化辅助函数。"""
from __future__ import annotations

from datetime import datetime
from typing import Dict, List, Optional

from sqlalchemy.orm import Session

from .config import DEPTH_ZH, DIMENSION_ZH, LEVEL_ZH
from .memory.engine import get_states_view, view_state
from .memory.status import needs_consolidation, task_stage
from .models import (
    Course,
    CourseTask,
    Document,
    KnowledgeUnit,
    LearningEvent,
    MemoryClaim,
    StudentState,
    TaskDependency,
    TeachingIntervention,
    utcnow,
)
from .tutoring.scheduler import ACTION_ZH, task_summary


def _iso(dt: Optional[datetime]) -> Optional[str]:
    return dt.isoformat() if dt else None


def course_summary(session: Session, course: Course, now: Optional[datetime] = None) -> dict:
    now = now or utcnow()
    tasks = session.query(CourseTask).filter(CourseTask.course_id == course.id).all()
    units = session.query(KnowledgeUnit).filter(KnowledgeUnit.course_id == course.id).count()
    docs = session.query(Document).filter(Document.course_id == course.id).count()
    total = len(tasks)
    completed = sum(1 for t in tasks if t.status == "completed")
    report = (course.meta or {}).get("compile_report") or {}
    states = get_states_view(session, course.user_id, course.id, now)
    weak = 0
    for uid, dims in states.items():
        if any(d["mastery"] < 0.65 or d["conflict"] or d["needs_verification"] for d in dims.values()):
            weak += 1
    return {
        "id": course.id,
        "user_id": course.user_id,
        "title": course.title,
        "goal": course.goal,
        "depth": course.depth,
        "depth_zh": DEPTH_ZH.get(course.depth, course.depth),
        "time_budget_minutes": course.time_budget_minutes,
        "preferences": course.preferences or {},
        "status": course.status,
        "created_at": _iso(course.created_at),
        "updated_at": _iso(course.updated_at),
        "document_count": docs,
        "unit_count": units,
        "task_count": total,
        "completed_tasks": completed,
        "completion_rate": round(completed / total, 4) if total else 0.0,
        "planned_minutes": report.get("total_estimated_minutes", sum(t.estimated_minutes for t in tasks)),
        "feasible": report.get("feasible"),
        "coverage_rate": report.get("coverage_rate"),
        "extraction_mode": (course.meta or {}).get("extraction_mode"),
        "weak_unit_count": weak,
        "error": (course.meta or {}).get("error"),
    }


def task_view(
    session: Session,
    task: CourseTask,
    deps: Optional[List[TaskDependency]] = None,
    task_titles: Optional[Dict[int, str]] = None,
) -> dict:
    data = task_summary(task)
    data["meta"] = {
        k: v
        for k, v in (task.meta or {}).items()
        if k not in {"material_cache"}
    }
    if deps is not None and task_titles is not None:
        prereqs = []
        for d in deps:
            if d.task_id != task.id:
                continue
            prereqs.append(
                {
                    "task_id": d.depends_on_task_id,
                    "title": task_titles.get(d.depends_on_task_id, ""),
                    "dep_type": d.dep_type,
                    "completed": False,
                }
            )
        data["prerequisites"] = prereqs
    else:
        data["prerequisites"] = []
    return data


def course_detail(session: Session, course: Course, now: Optional[datetime] = None) -> dict:
    now = now or utcnow()
    summary = course_summary(session, course, now)
    tasks = session.query(CourseTask).filter(CourseTask.course_id == course.id).order_by(CourseTask.order_index).all()
    task_titles = {t.id: t.title for t in tasks}
    completed_ids = {t.id for t in tasks if t.status == "completed"}
    deps = session.query(TaskDependency).filter(TaskDependency.course_id == course.id).all()
    states = get_states_view(session, course.user_id, course.id, now)
    task_views = []
    for t in tasks:
        tv = task_view(session, t, deps, task_titles)
        for p in tv["prerequisites"]:
            p["completed"] = p["task_id"] in completed_ids
        stage, stage_label = task_stage(t.status, t.level, states.get(t.unit_id))
        tv["mastery_stage"] = stage
        tv["mastery_stage_zh"] = stage_label
        tv["consolidation"] = bool(t.status == "completed" and needs_consolidation(t.status, (states.get(t.unit_id) or {}).get(t.level)))
        task_views.append(tv)

    units = session.query(KnowledgeUnit).filter(KnowledgeUnit.course_id == course.id).order_by(KnowledgeUnit.id).all()
    unit_views = []
    for u in units:
        dims = states.get(u.id, {})
        unit_views.append(
            {
                "id": u.id,
                "node_id": u.node_id,
                "title": u.title,
                "aliases": u.aliases or [],
                "description": u.description,
                "learning_objectives": u.learning_objectives or [],
                "prerequisite_unit_ids": u.prerequisite_unit_ids or [],
                "difficulty": u.difficulty,
                "estimated_minutes": u.estimated_minutes,
                "assessment_capabilities": u.assessment_capabilities or [],
                "detail_names": (u.meta or {}).get("detail_names", []),
                "last_category": (u.meta or {}).get("last_category"),
                "goal_relevance": (u.meta or {}).get("goal_relevance"),
                "source_count": len(u.source_refs or []),
                "states": dims,
                "mastery_avg": round(sum(d["mastery"] for d in dims.values()) / len(dims), 4) if dims else None,
                "conflict": any(d["conflict"] or d["needs_verification"] for d in dims.values()),
            }
        )

    meta = course.meta or {}
    documents = []
    for d in session.query(Document).filter(Document.course_id == course.id).order_by(Document.id).all():
        documents.append(
            {
                "id": d.id,
                "title": d.title,
                "filename": d.filename,
                "doc_type": d.doc_type,
                "pages": d.page_count,
                "chars": d.char_count,
                "status": d.status,
                "meta": d.meta or {},
            }
        )
    return {
        **summary,
        "compile_report": meta.get("compile_report") or {},
        "migration": meta.get("migration") or {"inherited": [], "diagnostic_required": [], "skipped": []},
        "graph_stats": meta.get("graph_stats") or {},
        "steps": meta.get("steps") or [],
        "llm": meta.get("llm") or {},
        "documents": documents,
        "units": unit_views,
        "tasks": task_views,
    }


def graph_view(session: Session, course: Course, now: Optional[datetime] = None) -> dict:
    from .knowledge.fusion import get_graph

    now = now or utcnow()
    data = get_graph(session, course.id)
    units = {u.id: u for u in session.query(KnowledgeUnit).filter(KnowledgeUnit.course_id == course.id).all()}
    states = get_states_view(session, course.user_id, course.id, now)
    node_by_id = {n["id"]: n for n in data["nodes"]}
    for n in data["nodes"]:
        uid = (n.get("meta") or {}).get("unit_id")
        n["unit_id"] = uid
        u = units.get(uid)
        n["unit_title"] = u.title if u else None
        dims = states.get(uid, {}) if uid else {}
        if dims:
            n["mastery_avg"] = round(sum(d["mastery"] for d in dims.values()) / len(dims), 4)
            n["conflict"] = any(d["conflict"] or d["needs_verification"] for d in dims.values())
            n["mastery_by_dim"] = {k: {"mastery": v["mastery"], "confidence": v["confidence"]} for k, v in dims.items()}
        else:
            n["mastery_avg"] = None
            n["conflict"] = False
            n["mastery_by_dim"] = {}
        if n["is_learning_unit"]:
            n["label"] = n["name"]
        else:
            n["label"] = n["name"]
    memory_by_unit = {
        str(uid): {"title": units[uid].title if uid in units else "", "dimensions": dims}
        for uid, dims in states.items()
    }
    return {
        "nodes": data["nodes"],
        "edges": data["edges"],
        "memory_by_unit": memory_by_unit,
        "legend": {
            "node_types": sorted({n["node_type"] for n in data["nodes"]}),
            "relation_types": sorted({e["relation_type"] for e in data["edges"]}),
        },
    }


def event_view(e: LearningEvent) -> dict:
    return {
        "id": e.id,
        "event_type": e.event_type,
        "task_id": e.task_id,
        "unit_id": e.unit_id,
        "payload": e.payload or {},
        "created_at": _iso(e.created_at),
        "deleted": bool(e.deleted),
    }


def claim_view(c: MemoryClaim, unit_title: str = "") -> dict:
    return {
        "id": c.id,
        "unit_id": c.unit_id,
        "unit_title": unit_title,
        "dimension": c.dimension,
        "dimension_zh": DIMENSION_ZH.get(c.dimension, c.dimension),
        "claim_text": c.claim_text,
        "mastery": c.mastery,
        "confidence": c.confidence,
        "status": c.status,
        "version": c.version,
        "evidence_event_ids": c.evidence_event_ids or [],
        "meta": c.meta or {},
        "created_at": _iso(c.created_at),
        "updated_at": _iso(c.updated_at),
    }


def memory_view(session: Session, course: Course, now: Optional[datetime] = None) -> dict:
    now = now or utcnow()
    units = session.query(KnowledgeUnit).filter(KnowledgeUnit.course_id == course.id).order_by(KnowledgeUnit.id).all()
    unit_titles = {u.id: u.title for u in units}
    states = get_states_view(session, course.user_id, course.id, now)
    claims = (
        session.query(MemoryClaim)
        .filter(MemoryClaim.course_id == course.id, MemoryClaim.user_id == course.user_id)
        .order_by(MemoryClaim.unit_id, MemoryClaim.dimension, MemoryClaim.version)
        .all()
    )
    claims_by_unit_dim: Dict[tuple, List[dict]] = {}
    for c in claims:
        claims_by_unit_dim.setdefault((c.unit_id, c.dimension), []).append(claim_view(c, unit_titles.get(c.unit_id, "")))

    units_view = []
    conflicts = []
    for u in units:
        dims = states.get(u.id, {})
        unit_claims = {dim: claims_by_unit_dim.get((u.id, dim), []) for dim in dims}
        unit_state_views = []
        for dim, st in dims.items():
            cl = unit_claims.get(dim, [])
            active = next((c for c in reversed(cl) if c["status"] == "active"), None)
            disputed = next((c for c in reversed(cl) if c["status"] == "disputed"), None)
            unit_state_views.append({**st, "active_claim": active, "disputed_claim": disputed, "claim_count": len(cl)})
            if st["conflict"] or st["needs_verification"]:
                conflicts.append(
                    {
                        "unit_id": u.id, "unit_title": u.title, "dimension": dim, "dimension_zh": st["dimension_zh"],
                        "mastery": st["mastery"], "confidence": st["confidence"], "conflict": st["conflict"],
                        "needs_verification": st["needs_verification"], "disputed_claim": disputed,
                    }
                )
        if unit_state_views or unit_claims:
            units_view.append(
                {
                    "unit_id": u.id,
                    "unit_title": u.title,
                    "description": u.description,
                    "states": unit_state_views,
                    "claims": [
                        c
                        for dim in unit_claims
                        for c in unit_claims[dim]
                    ],
                }
            )

    events = (
        session.query(LearningEvent)
        .filter(LearningEvent.user_id == course.user_id, LearningEvent.course_id == course.id)
        .order_by(LearningEvent.id.desc())
        .limit(200)
        .all()
    )
    interventions = (
        session.query(TeachingIntervention)
        .filter(TeachingIntervention.course_id == course.id)
        .order_by(TeachingIntervention.id.desc())
        .limit(60)
        .all()
    )
    return {
        "units": units_view,
        "conflicts": conflicts,
        "events": [event_view(e) for e in events],
        "interventions": [
            {
                "id": i.id, "action": i.action, "action_zh": ACTION_ZH.get(i.action, i.action),
                "task_id": i.task_id, "unit_id": i.unit_id, "rationale": i.rationale,
                "meta": i.meta or {}, "created_at": _iso(i.created_at),
            }
            for i in interventions
        ],
        "summary": {
            "unit_count": len(units_view),
            "state_count": sum(len(v["states"]) for v in units_view),
            "claim_count": len(claims),
            "conflict_count": len(conflicts),
            "event_count": session.query(LearningEvent).filter(LearningEvent.course_id == course.id).count(),
        },
    }


def task_detail_view(session: Session, course: Course, task: CourseTask) -> dict:
    unit = session.get(KnowledgeUnit, task.unit_id)
    tasks = session.query(CourseTask).filter(CourseTask.course_id == course.id).all()
    titles = {t.id: t.title for t in tasks}
    deps = session.query(TaskDependency).filter(TaskDependency.course_id == course.id).all()
    completed = {t.id for t in tasks if t.status == "completed"}
    data = task_view(session, task, deps, titles)
    for p in data["prerequisites"]:
        p["completed"] = p["task_id"] in completed
    data["unit"] = {
        "id": unit.id,
        "title": unit.title,
        "aliases": unit.aliases or [],
        "description": unit.description,
        "learning_objectives": unit.learning_objectives or [],
        "difficulty": unit.difficulty,
        "estimated_minutes": unit.estimated_minutes,
        "detail_names": (unit.meta or {}).get("detail_names", []),
        "source_refs": unit.source_refs or [],
        "assessment_capabilities": unit.assessment_capabilities or [],
        "meta": unit.meta or {},
    } if unit else None
    return data
