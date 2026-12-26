"""演示数据生成：用内置样本文本构建课程并模拟一段学习历史。

场景（全部为通用机制，不依赖具体学科）：
  1. 某单元已掌握，但多天未复习 -> 遗忘风险触发 REVIEW；
  2. 某单元理解尚可、应用薄弱 -> 弱项 REMEDIATE/PRACTICE；
  3. 某单元先有高掌握证据、后出现高可信的失败证据 -> 冲突待诊断 DIAGNOSE；
  4. 任务状态、学习事件和记忆声明均由同一套 record_evidence 流程产生。
"""
from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path
from typing import Dict, List, Optional

from sqlalchemy.orm import Session

from .config import SAMPLE_DIR
from .memory.engine import record_evidence
from .memory.event_store import append_event
from .models import Course, CourseTask, StudentState, utcnow
from .pipeline import build_course_from_files


def list_sample_files() -> List[dict]:
    out = []
    if not SAMPLE_DIR.exists():
        return out
    for p in sorted(SAMPLE_DIR.glob("*.md")):
        title = p.stem
        desc = ""
        try:
            for line in p.read_text(encoding="utf-8").splitlines():
                if line.startswith("# "):
                    title = line[2:].strip()
                    break
            for line in p.read_text(encoding="utf-8").splitlines():
                if line.startswith("定义："):
                    desc = line[3:].strip()[:120]
                    break
        except Exception:
            pass
        out.append({"filename": p.name, "title": title, "description": desc})
    return out


def sample_paths(names: Optional[List[str]] = None) -> List[Path]:
    files = sorted(SAMPLE_DIR.glob("*.md"))
    if names:
        wanted = set(names)
        files = [p for p in files if p.name in wanted or p.stem in wanted]
    return files


def simulate_history(session: Session, course: Course, now=None) -> dict:
    """为演示课程生成一段可复现的学习历史。"""
    now = now or utcnow()
    tasks = (
        session.query(CourseTask)
        .filter(CourseTask.course_id == course.id)
        .order_by(CourseTask.order_index)
        .all()
    )
    if not tasks:
        return {"simulated": 0}

    # 按单元分组任务（同一单元 understand / apply / analyze 相邻）
    by_unit: Dict[int, List[CourseTask]] = {}
    for t in tasks:
        by_unit.setdefault(t.unit_id, []).append(t)
    unit_ids = list(by_unit.keys())

    def evidence_for(task: CourseTask, score: float, days_ago: float, result: str, payload_extra: Optional[dict] = None) -> dict:
        ts = now - timedelta(days=days_ago)
        ev = append_event(
            session, course.user_id, course.id, "answer_submitted",
            payload={
                "task_id": task.id, "unit_id": task.unit_id, "simulated": True,
                "score": score, "result": result, "question_type": "simulated_answer",
                "grading_method": "simulated", "grading_confidence": 0.95,
                "evidence_strength": 0.95, **(payload_extra or {}),
            },
            task_id=task.id, unit_id=task.unit_id, created_at=ts,
        )
        mem = record_evidence(
            session, course.user_id, course.id,
            {
                "unit_id": task.unit_id,
                "dimension": task.level,
                "score": score,
                "evidence_strength": 0.95,
                "grading_confidence": 0.95,
                "result": result,
            },
            event=ev, now=ts,
        )
        return {"event_id": ev.id, "change_kind": mem["change_kind"], "after": mem["after"]}

    timeline = []

    # 课程导入事件
    start_ev = append_event(
        session, course.user_id, course.id, "course_created",
        payload={"title": course.title, "goal": course.goal, "depth": course.depth,
                 "sample": "edutrace demo seed"},
        created_at=now - timedelta(days=30),
    )
    timeline.append({"event_id": start_ev.id, "type": "course_created"})

    # ---- 场景 A：遗忘风险（第 1 个单元已掌握 26 天未复习）----
    if len(unit_ids) >= 1:
        u_tasks = by_unit[unit_ids[0]]
        for i, task in enumerate(u_tasks):
            ts_days = 26 + (len(u_tasks) - i) * 0.2
            res = evidence_for(task, 0.96, ts_days, "correct", {"simulated_scenario": "mastered_long_ago"})
            timeline.append({"task_id": task.id, "action": "answer", "score": 0.96, **res})
            task.status = "completed"
            append_event(
                session, course.user_id, course.id, "task_completed",
                payload={"task_id": task.id, "task_title": task.title, "score": 0.96, "simulated": True},
                task_id=task.id, unit_id=task.unit_id, created_at=now - timedelta(days=ts_days),
            )
        # 增加一次成功复习记录以延长半衰期，但仍在衰减
        states = session.query(StudentState).filter_by(course_id=course.id, unit_id=unit_ids[0]).all()
        for st in states:
            st.review_count = 1
        append_event(
            session, course.user_id, course.id, "review_completed",
            payload={"note": "26 天前完成过一次间隔复习", "unit_id": unit_ids[0], "simulated": True},
            unit_id=unit_ids[0], created_at=now - timedelta(days=18),
        )

    # ---- 场景 B：理解尚可、应用薄弱（第 2 个单元）----
    if len(unit_ids) >= 2:
        u_tasks = by_unit[unit_ids[1]]
        und = next((t for t in u_tasks if t.level == "understand"), u_tasks[0])
        app = next((t for t in u_tasks if t.level == "apply"), None)
        res = evidence_for(und, 0.9, 5.0, "correct", {"simulated_scenario": "understand_ok"})
        timeline.append({"task_id": und.id, "action": "answer", "score": 0.9, **res})
        und.status = "completed"
        append_event(
            session, course.user_id, course.id, "task_completed",
            payload={"task_id": und.id, "task_title": und.title, "score": 0.9, "simulated": True},
            task_id=und.id, unit_id=und.unit_id, created_at=now - timedelta(days=5),
        )
        if app is not None:
            res = evidence_for(app, 0.05, 2.0, "incorrect", {"simulated_scenario": "apply_weak"})
            timeline.append({"task_id": app.id, "action": "answer", "score": 0.05, **res})
            app.status = "in_progress"
            append_event(
                session, course.user_id, course.id, "task_started",
                payload={"task_id": app.id, "task_title": app.title, "simulated": True},
                task_id=app.id, unit_id=app.unit_id, created_at=now - timedelta(days=2.1),
            )

    # ---- 场景 C：矛盾证据 -> 冲突待诊断（第 3 个单元应用维度）----
    if len(unit_ids) >= 3:
        u_tasks = by_unit[unit_ids[2]]
        target = next((t for t in u_tasks if t.level == "apply"), None) or u_tasks[-1]
        res = evidence_for(target, 0.95, 2.5, "correct", {"simulated_scenario": "conflict_high_then_low"})
        timeline.append({"task_id": target.id, "action": "answer", "score": 0.95, **res})
        res2 = evidence_for(target, 0.0, 0.25, "incorrect", {"simulated_scenario": "conflict_high_then_low"})
        timeline.append({"task_id": target.id, "action": "answer", "score": 0.0, **res2})
        target.status = "in_progress"

    # ---- 场景 D：正常推进中（第 4 个单元若有）----
    if len(unit_ids) >= 4:
        u_tasks = by_unit[unit_ids[3]]
        first = u_tasks[0]
        res = evidence_for(first, 0.55, 1.5, "partial", {"simulated_scenario": "in_progress"})
        timeline.append({"task_id": first.id, "action": "answer", "score": 0.55, **res})
        first.status = "in_progress"
        append_event(
            session, course.user_id, course.id, "task_started",
            payload={"task_id": first.id, "task_title": first.title, "simulated": True},
            task_id=first.id, unit_id=first.unit_id, created_at=now - timedelta(days=1.6),
        )

    session.flush()
    return {
        "simulated_answers": sum(1 for t in timeline if t.get("action") == "answer"),
        "timeline": timeline,
    }


def seed_demo_course(
    session: Session,
    user_id: int = 1,
    force: bool = False,
    now=None,
) -> dict:
    """创建（或复用）演示课程。返回 {course_id, created}。"""
    now = now or utcnow()
    existing = (
        session.query(Course)
        .filter(Course.user_id == user_id, Course.title == "演示课程：数据结构个性化学习")
        .order_by(Course.id.desc())
        .first()
    )
    if existing is not None and not force:
        return {"course_id": existing.id, "created": False}

    names = ["教材A_数据结构理论.md", "教材B_数据结构实践.md", "教材C_数据结构进阶.md"]
    paths = [p for p in sample_paths(names)]
    if not paths:
        paths = sample_paths(None)[:3]
    files = [{"filename": p.name, "content": p.read_bytes()} for p in paths]
    course = build_course_from_files(
        session, user_id,
        title="演示课程：数据结构个性化学习",
        goal="系统掌握排序、查找与哈希表，并应用于算法设计",
        depth="apply",
        time_budget_minutes=320,
        preferences={"focus_topics": ["排序", "查找", "哈希表"], "style": "balanced"},
        files=files,
    )
    # 把创建/更新时间回拨，令时间线自然
    course.created_at = now - timedelta(days=30)
    sim = simulate_history(session, course, now)
    meta = dict(course.meta or {})
    meta["demo"] = {"seeded": True, "simulation": {"simulated_answers": sim.get("simulated_answers", 0)}}
    course.meta = meta
    session.flush()
    return {"course_id": course.id, "created": True, "simulation": sim.get("simulated_answers", 0)}
