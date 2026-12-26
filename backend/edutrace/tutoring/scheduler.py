"""自适应教学调度器：根据课程任务图与长期记忆选择下一教学动作。

优先级公式：
    P(k) = αG_k + βW_k + γU_k + δF_k + ηB_k - λC_k
    G 目标相关度 / W 知识薄弱度 / U 状态不确定度 / F 遗忘风险 / B 后续影响 / C 时间成本
硬性约束：未完成硬性先修的任务不进入新知识学习候选；冲突与复习任务可被优先诊断/复习。
"""
from __future__ import annotations

from datetime import datetime
from typing import Dict, List, Optional, Set, Tuple

from sqlalchemy.orm import Session

from ..config import (
    CONSOLIDATION_THRESHOLD,
    LEVEL_DIMENSION,
    LEVEL_ZH,
    PRIORITY_WEIGHTS,
    REVIEW_FORGETTING_THRESHOLD,
)
from ..curriculum.prerequisite import downstream_closure
from ..memory.engine import get_states_view
from ..memory.status import learning_stage, needs_consolidation, stage_zh
from ..models import Course, CourseTask, KnowledgeUnit, TaskDependency, TeachingIntervention, utcnow

ACTION_ZH = {
    "INTRODUCE": "引入新知识",
    "EXPLAIN": "系统讲解",
    "DEMONSTRATE": "案例演示",
    "HINT": "给出提示",
    "DIAGNOSE": "诊断性提问",
    "REMEDIATE": "针对性补救",
    "PRACTICE": "练习巩固",
    "ASSESS": "评估验证",
    "REVIEW": "复习回顾",
    "ADVANCE": "推进下一内容",
    "REPLAN": "重新规划",
    "COMPLETE": "完成课程",
}


def _task_meta(task: CourseTask) -> dict:
    return task.meta or {}


def task_summary(task: CourseTask) -> dict:
    meta = _task_meta(task)
    return {
        "id": task.id,
        "course_id": task.course_id,
        "unit_id": task.unit_id,
        "title": task.title,
        "level": task.level,
        "level_zh": LEVEL_ZH.get(task.level, task.level),
        "objectives": task.objectives or [],
        "order_index": task.order_index,
        "estimated_minutes": task.estimated_minutes,
        "category": task.category,
        "category_zh": meta.get("category_zh", task.category),
        "status": task.status,
        "unit_title": meta.get("unit_title"),
        "difficulty": meta.get("difficulty"),
        "relevance": meta.get("relevance", 0.0),
    }


class _Context:
    def __init__(self, session: Session, course: Course, now: Optional[datetime] = None):
        self.session = session
        self.course = course
        self.now = now or utcnow()
        self.tasks: List[CourseTask] = (
            session.query(CourseTask).filter(CourseTask.course_id == course.id).order_by(CourseTask.order_index).all()
        )
        self.task_by_id = {t.id: t for t in self.tasks}
        self.units: Dict[int, KnowledgeUnit] = {
            u.id: u for u in session.query(KnowledgeUnit).filter(KnowledgeUnit.course_id == course.id).all()
        }
        deps = session.query(TaskDependency).filter(TaskDependency.course_id == course.id).all()
        self.hard_prereqs: Dict[int, Set[int]] = {t.id: set() for t in self.tasks}
        self.recommended_prereqs: Dict[int, Set[int]] = {t.id: set() for t in self.tasks}
        self.dependents: Dict[int, List[int]] = {t.id: [] for t in self.tasks}
        for d in deps:
            if d.task_id not in self.task_by_id or d.depends_on_task_id not in self.task_by_id:
                continue
            if (d.dep_type or "hard") == "hard":
                self.hard_prereqs[d.task_id].add(d.depends_on_task_id)
            else:
                self.recommended_prereqs[d.task_id].add(d.depends_on_task_id)
            self.dependents[d.depends_on_task_id].append(d.task_id)
        self.states: Dict[int, Dict[str, dict]] = get_states_view(session, course.user_id, course.id, self.now)
        self.downstream_count: Dict[int, int] = {}
        for t in self.tasks:
            self.downstream_count[t.id] = len(downstream_closure(t.id, self.dependents))
        max_down = max(self.downstream_count.values()) if self.downstream_count else 1
        self.max_downstream = max(1, max_down)
        self.max_minutes = max([t.estimated_minutes for t in self.tasks] + [1])

    def actual_state(self, task: CourseTask) -> Optional[dict]:
        """返回任务目标维度的真实学习状态（没有证据时返回 None，不使用代理先验）。"""
        dim = LEVEL_DIMENSION.get(task.level, "understand")
        return (self.states.get(task.unit_id) or {}).get(dim)

    def effective_state(self, task: CourseTask) -> dict:
        unit_states = self.states.get(task.unit_id, {})
        dim = LEVEL_DIMENSION.get(task.level, "understand")
        if dim in unit_states:
            st = dict(unit_states[dim])
            st["is_proxy"] = False
            st["target_dimension"] = dim
            return st
        # 参考较低能力维度作为先验（不作为直接证据）
        chain = {"apply": ["understand"], "analyze": ["understand", "apply"]}.get(task.level, [])
        for lower in chain:
            if lower in unit_states and unit_states[lower].get("evidence_count", 0) > 0:
                ls = unit_states[lower]
                proxy_mastery = ls["mastery"] * (0.62 if task.level == "apply" else 0.48)
                return {
                    "unit_id": task.unit_id,
                    "dimension": dim,
                    "dimension_zh": "应用（基于理解维度推断）" if task.level == "apply" else "分析（基于较低维度推断）",
                    "mastery": round(proxy_mastery, 4),
                    "mastery_at_update": round(proxy_mastery, 4),
                    "confidence": round(ls["confidence"] * 0.45, 4),
                    "evidence_count": 0,
                    "conflict": False,
                    "conflict_direction": "",
                    "needs_verification": False,
                    "last_evidence_score": None,
                    "forgetting_risk": 0.0,
                    "half_life_days": 7.0,
                    "days_since_update": 0.0,
                    "review_count": 0,
                    "updated_at": None,
                    "is_proxy": True,
                    "proxy_from": lower,
                    "target_dimension": dim,
                }
        return {
            "unit_id": task.unit_id,
            "dimension": dim,
            "dimension_zh": "无学习证据",
            "mastery": 0.25,
            "mastery_at_update": 0.25,
            "confidence": 0.0,
            "evidence_count": 0,
            "conflict": False,
            "conflict_direction": "",
            "needs_verification": False,
            "last_evidence_score": None,
            "forgetting_risk": 0.0,
            "half_life_days": 7.0,
            "days_since_update": 0.0,
            "review_count": 0,
            "updated_at": None,
            "is_proxy": False,
            "target_dimension": dim,
        }

    def priority(self, task: CourseTask) -> dict:
        st = self.effective_state(task)
        w = PRIORITY_WEIGHTS
        meta = _task_meta(task)
        G = float(meta.get("relevance", 0.0) or 0.0)
        if task.category == "extension":
            G = min(G, 0.35)
        elif task.category == "prerequisite":
            G = max(G, 0.45)
        W = 1.0 - float(st["mastery"])
        U = 1.0 - float(st["confidence"])
        F = float(st["forgetting_risk"])
        B = self.downstream_count.get(task.id, 0) / self.max_downstream
        C = float(task.estimated_minutes) / self.max_minutes
        score = w["goal"] * G + w["weakness"] * W + w["uncertainty"] * U + w["forgetting"] * F + w["impact"] * B - w["cost"] * C
        return {
            "score": round(score, 4),
            "components": {
                "goal_relevance": round(G, 4),
                "weakness": round(W, 4),
                "uncertainty": round(U, 4),
                "forgetting_risk": round(F, 4),
                "downstream_impact": round(B, 4),
                "time_cost": round(C, 4),
            },
            "downstream_tasks": self.downstream_count.get(task.id, 0),
        }

    def prerequisites_completed(self, task: CourseTask) -> bool:
        for p in self.hard_prereqs.get(task.id, set()):
            pt = self.task_by_id.get(p)
            if pt is None or pt.status != "completed":
                return False
        return True


def _decide_action(ctx: _Context, task: CourseTask, state: dict) -> Tuple[str, str]:
    unit_title = _task_meta(task).get("unit_title") or (ctx.units.get(task.unit_id).title if ctx.units.get(task.unit_id) else task.title)
    dim_zh = state.get("dimension_zh", "")
    m = float(state.get("mastery", 0.25))
    c = float(state.get("confidence", 0.0))
    ec = int(state.get("evidence_count", 0) or 0)
    prefs = ctx.course.preferences or {}
    style = (prefs.get("style") or prefs.get("preference") or "").lower()
    case_first = style in {"case_first", "practice_first", "案例优先", "实践优先"}

    if state.get("conflict"):
        return "DIAGNOSE", f"「{unit_title}」的「{dim_zh}」状态出现矛盾证据（当前掌握度约 {m:.0%}，但最近证据与既有判断明显不一致），需要先进行诊断性提问确认，避免错误记忆影响后续教学。"
    if state.get("needs_verification"):
        return "DIAGNOSE", f"「{unit_title}」的「{dim_zh}」状态来自其他课程的参考记忆（掌握度约 {m:.0%}），但目标深度不同，需通过诊断性提问重新确认。"
    if ec == 0:
        if state.get("is_proxy"):
            return "DEMONSTRATE", f"你在「{unit_title}」的较低维度已有不错的表现，但「{dim_zh}」尚无直接证据。先用案例演示建立联系，再进入练习。"
        pending = [
            (ctx.task_by_id.get(pid).title if ctx.task_by_id.get(pid) else f"任务#{pid}")
            for pid in ctx.hard_prereqs.get(task.id, set())
            if ctx.task_by_id.get(pid) is None or ctx.task_by_id[pid].status != "completed"
        ]
        if pending:
            return "INTRODUCE", (
                f"「{unit_title}」的「{dim_zh}」尚无学习证据；但该任务的先修任务（{'、'.join(pending)}）尚未完成，"
                "建议先完成先修内容，再学习本任务。"
            )
        return "INTRODUCE", f"「{unit_title}」的「{dim_zh}」维度尚无学习证据，且所有硬性先修任务均已完成，建议先引入新知识。"
    if m < 0.35:
        return "REMEDIATE", f"「{unit_title}」的「{dim_zh}」掌握度仅约 {m:.0%}，说明存在明确知识缺口，先进行针对性补救讲解，再重新练习。"
    if m < 0.65:
        if task.level in {"apply", "analyze"} or case_first:
            return "DEMONSTRATE", f"「{unit_title}」的「{dim_zh}」掌握度约 {m:.0%}，处于初步理解阶段；通过案例演示展示如何运用，再让你独立练习。"
        return "EXPLAIN", f"「{unit_title}」的「{dim_zh}」掌握度约 {m:.0%}，理解尚不稳定，先系统讲解关键区别与适用条件。"
    if m < 0.80 or c < 0.50:
        if task.level == "understand":
            return "ASSESS", f"「{unit_title}」的「{dim_zh}」已有一定基础（掌握度约 {m:.0%}，置信度 {c:.0%}），需要通过评估题确认是否达到掌握标准。"
        return "PRACTICE", f"「{unit_title}」的「{dim_zh}」掌握度约 {m:.0%}，但置信度 {c:.0%} 仍需提升，建议通过练习巩固应用能力。"
    return "ASSESS", f"「{unit_title}」的「{dim_zh}」掌握度约 {m:.0%}，接近掌握标准，建议通过评估验证后再推进。"


def next_recommendation(session: Session, course: Course, now: Optional[datetime] = None) -> dict:
    ctx = _Context(session, course, now)
    if not ctx.tasks:
        return {
            "action": "REPLAN", "action_zh": ACTION_ZH["REPLAN"],
            "rationale": "该课程尚未生成可执行的教学任务，需要重新编排课程。",
            "task": None, "task_id": None, "is_review": False, "all_completed": False,
            "priority": None, "state": None,
        }

    # 1) 冲突/待诊断状态优先处理（即使任务已完成也要重新确认）
    conflicted = []
    for unit_id, dims in ctx.states.items():
        for dim, st in dims.items():
            if st.get("conflict") or st.get("needs_verification"):
                conflicted.append((unit_id, dim, st))
    if conflicted:
        # 冲突/待验证状态按掌握度从高到低处理；若某单元在当前任务计划中没有对应任务
        # （例如重编排后该单元未纳入），跳过它并继续检查下一个，而不是退出冲突分支。
        ordered = sorted(conflicted, key=lambda x: (-float(x[2].get("mastery", 0)), x[0], x[1]))
        for unit_id, dim, st in ordered:
            candidates = [t for t in ctx.tasks if t.unit_id == unit_id and LEVEL_DIMENSION.get(t.level) == dim]
            if not candidates:
                candidates = [t for t in ctx.tasks if t.unit_id == unit_id]
            if not candidates:
                continue
            # 未完成任务优先，其次最近层级
            candidates.sort(key=lambda t: (t.status == "completed", t.order_index))
            task = candidates[0]
            st_eff = ctx.effective_state(task)
            action, rationale = _decide_action(ctx, task, st_eff)
            if action != "DIAGNOSE":
                action = "DIAGNOSE"
            return {
                "action": action, "action_zh": ACTION_ZH[action], "rationale": rationale,
                "task": task_summary(task), "task_id": task.id, "is_review": False,
                "all_completed": False, "priority": ctx.priority(task), "state": st_eff,
                "consolidation": False,
                "mastery_stage": learning_stage(task.status, st_eff),
                "mastery_stage_zh": stage_zh(learning_stage(task.status, st_eff)),
            }

    completed = [t for t in ctx.tasks if t.status == "completed"]
    remaining = [t for t in ctx.tasks if t.status != "completed"]

    # 2) 复习候选：已完成任务对应的状态遗忘风险较高
    review_candidates = []
    for task in completed:
        dim = LEVEL_DIMENSION.get(task.level, "understand")
        st = (ctx.states.get(task.unit_id) or {}).get(dim)
        if not st or st.get("conflict") or st.get("needs_verification"):
            continue
        if st.get("evidence_count", 0) <= 0:
            continue
        # 以衰减前掌握度判断是否属于“曾经掌握、现在有遗忘风险”
        if st["mastery_at_update"] >= 0.50 and st["forgetting_risk"] >= REVIEW_FORGETTING_THRESHOLD:
            review_candidates.append((st["forgetting_risk"] * st["mastery_at_update"], task, st))
    review_candidates.sort(key=lambda x: -x[0])

    # 3) 可学习的未完成任务
    available = [t for t in remaining if ctx.prerequisites_completed(t)]
    ranked = []
    for task in available:
        st = ctx.effective_state(task)
        pr = ctx.priority(task)
        ranked.append((pr["score"], task, st, pr))
    ranked.sort(key=lambda x: (-x[0], x[1].order_index))

    if review_candidates:
        _, rtask, rst = review_candidates[0]
        unit_title = _task_meta(rtask).get("unit_title") or rtask.title
        rationale = (
            f"「{unit_title}」的「{rst.get('dimension_zh')}」掌握度约 {rst['mastery']:.0%}，"
            f"但距上次学习已有 {rst.get('days_since_update', 0):.1f} 天，按遗忘曲线估计复习风险约 {rst['forgetting_risk']:.0%}，"
            "建议先安排一次间隔复习，防止已掌握知识退化。"
        )
        return {
            "action": "REVIEW", "action_zh": ACTION_ZH["REVIEW"], "rationale": rationale,
            "task": task_summary(rtask), "task_id": rtask.id, "is_review": True,
            "all_completed": False, "priority": ctx.priority(rtask), "state": rst,
            "consolidation": False,
            "mastery_stage": learning_stage(rtask.status, rst), "mastery_stage_zh": stage_zh(learning_stage(rtask.status, rst)),
        }

    # 2.5) 巩固候选：任务已通过但掌握度仍低于巩固阈值（< CONSOLIDATION_THRESHOLD），
    #      优先巩固再推进后续内容，避免“练习通过但未掌握”被当作先修已掌握。
    consolidation_candidates = []
    for task in completed:
        st = ctx.actual_state(task)
        if not st or st.get("conflict") or st.get("needs_verification"):
            continue
        if needs_consolidation(task.status, st):
            consolidation_candidates.append(
                (float(st.get("mastery_at_update") or st.get("mastery") or 0.0), float(st.get("confidence") or 0.0), task, st)
            )
    consolidation_candidates.sort(key=lambda x: (x[0], x[1], x[2].order_index))
    if consolidation_candidates:
        _, _, ctask, cst = consolidation_candidates[0]
        unit_title = _task_meta(ctask).get("unit_title") or ctask.title
        action, base_reason = _decide_action(ctx, ctask, cst)
        if action not in {"REMEDIATE", "EXPLAIN", "DEMONSTRATE", "PRACTICE", "ASSESS"}:
            action = "PRACTICE"
        m = float(cst.get("mastery_at_update") or cst.get("mastery") or 0.0)
        c = float(cst.get("confidence") or 0.0)
        reason = (
            f"「{unit_title}」的「{cst.get('dimension_zh')}」已通过练习，但掌握度约 {m:.0%}（置信度 {c:.0%}），"
            f"未达到巩固标准 {int(round(CONSOLIDATION_THRESHOLD * 100))}%；建议先巩固该知识点，再推进依赖它的后续内容。"
            f"{base_reason}"
        )
        return {
            "action": action, "action_zh": ACTION_ZH[action], "rationale": reason,
            "task": task_summary(ctask), "task_id": ctask.id, "is_review": False,
            "all_completed": False, "priority": ctx.priority(ctask), "state": cst,
            "consolidation": True,
            "mastery_stage": learning_stage(ctask.status, cst), "mastery_stage_zh": stage_zh(learning_stage(ctask.status, cst)),
        }

    if not remaining:
        return {
            "action": "COMPLETE", "action_zh": ACTION_ZH["COMPLETE"],
            "rationale": "所有课程任务均已完成，且当前没有达到阈值的遗忘风险，可以回顾课程总结或生成新的学习目标。",
            "task": None, "task_id": None, "is_review": False, "all_completed": True,
            "priority": None, "state": None, "consolidation": False,
        }

    if not ranked:
        return {
            "action": "REPLAN", "action_zh": ACTION_ZH["REPLAN"],
            "rationale": "剩余任务的先修条件无法满足（可能存在未完成的前置任务或依赖异常），建议重新规划课程。",
            "task": None, "task_id": None, "is_review": False, "all_completed": False,
            "priority": None, "state": None, "consolidation": False,
        }

    score, task, st, pr = ranked[0]
    action, rationale = _decide_action(ctx, task, st)
    if action not in {"DIAGNOSE", "INTRODUCE", "REMEDIATE", "DEMONSTRATE", "EXPLAIN"}:
        rationale += f"（优先级 {score:.2f}：目标相关 {pr['components']['goal_relevance']:.2f}、薄弱度 {pr['components']['weakness']:.2f}、后续影响 {pr['components']['downstream_impact']:.2f}）"
    actual = ctx.actual_state(task) or st
    stage = learning_stage(task.status, actual)
    return {
        "action": action, "action_zh": ACTION_ZH[action], "rationale": rationale,
        "task": task_summary(task), "task_id": task.id, "is_review": False,
        "all_completed": False, "priority": pr, "state": st, "consolidation": False,
        "mastery_stage": stage, "mastery_stage_zh": stage_zh(stage),
        "ranked_available": [
            {"task_id": t.id, "title": t.title, "priority": p["score"], "components": p["components"]}
            for _, t, _, p in ranked[:6]
        ],
    }


def recommendation_for_task(session: Session, course: Course, task: CourseTask, now: Optional[datetime] = None) -> dict:
    """针对指定任务给出当前动作与调度理由（供课堂页按任务进入时使用）。"""
    ctx = _Context(session, course, now)
    st = ctx.effective_state(task)
    pr = ctx.priority(task)
    if (
        task.status == "completed"
        and not st.get("conflict")
        and not st.get("needs_verification")
        and st.get("evidence_count", 0) > 0
        and float(st.get("mastery_at_update") or 0.0) >= 0.50
        and float(st.get("forgetting_risk") or 0.0) >= REVIEW_FORGETTING_THRESHOLD
    ):
        unit_title = _task_meta(task).get("unit_title") or task.title
        rationale = (
            f"「{unit_title}」的「{st.get('dimension_zh')}」此前已掌握，但距上次学习已有 "
            f"{st.get('days_since_update', 0):.1f} 天，估计复习风险约 {st['forgetting_risk']:.0%}，"
            "建议通过一次间隔复习巩固记忆。"
        )
        return {
            "action": "REVIEW",
            "action_zh": ACTION_ZH["REVIEW"],
            "rationale": rationale,
            "state": st,
            "priority": pr,
        }
    action, rationale = _decide_action(ctx, task, st)
    return {
        "action": action,
        "action_zh": ACTION_ZH[action],
        "rationale": rationale,
        "state": st,
        "priority": pr,
        "consolidation": bool(task.status == "completed" and needs_consolidation(task.status, st)),
        "mastery_stage": learning_stage(task.status, st),
        "mastery_stage_zh": stage_zh(learning_stage(task.status, st)),
    }


def weak_points(session: Session, course: Course, now: Optional[datetime] = None) -> List[dict]:
    now = now or utcnow()
    ctx = _Context(session, course, now)
    out = []
    for unit_id, dims in ctx.states.items():
        unit = ctx.units.get(unit_id)
        if not unit:
            continue
        dim_views = list(dims.values())
        if not dim_views:
            continue
        low = [d for d in dim_views if d["mastery"] < 0.65 or d["conflict"] or d["needs_verification"]]
        if not low:
            continue
        avg_mastery = sum(d["mastery"] for d in dim_views) / len(dim_views)
        reasons = []
        if any(d["conflict"] for d in dim_views):
            reasons.append("存在矛盾证据，需要诊断")
        if any(d["needs_verification"] for d in dim_views):
            reasons.append("迁移状态待验证")
        if any(d["mastery"] < 0.4 for d in dim_views):
            reasons.append("掌握度偏低")
        if any(d["forgetting_risk"] >= REVIEW_FORGETTING_THRESHOLD for d in dim_views):
            reasons.append("存在遗忘风险")
        out.append(
            {
                "unit_id": unit_id,
                "unit_title": unit.title,
                "average_mastery": round(avg_mastery, 4),
                "dimensions": dim_views,
                "reasons": reasons or ["掌握度仍需提升"],
            }
        )
    out.sort(key=lambda x: (x["average_mastery"], -max([d["forgetting_risk"] for d in x["dimensions"]])))
    return out


def due_reviews(session: Session, course: Course, now: Optional[datetime] = None) -> List[dict]:
    now = now or utcnow()
    states = get_states_view(session, course.user_id, course.id, now)
    units = {u.id: u for u in session.query(KnowledgeUnit).filter(KnowledgeUnit.course_id == course.id).all()}
    out = []
    for unit_id, dims in states.items():
        for dim, st in dims.items():
            if st["evidence_count"] > 0 and st["mastery_at_update"] >= 0.50 and st["forgetting_risk"] >= REVIEW_FORGETTING_THRESHOLD:
                unit = units.get(unit_id)
                out.append(
                    {
                        "unit_id": unit_id,
                        "unit_title": unit.title if unit else f"单元#{unit_id}",
                        "dimension": dim,
                        "dimension_zh": st["dimension_zh"],
                        "mastery": st["mastery"],
                        "forgetting_risk": st["forgetting_risk"],
                        "days_since_update": st["days_since_update"],
                        "half_life_days": st["half_life_days"],
                    }
                )
    out.sort(key=lambda x: -(x["forgetting_risk"] * x["mastery"]))
    return out


def recent_interventions(session: Session, course_id: int, limit: int = 20) -> List[TeachingIntervention]:
    return (
        session.query(TeachingIntervention)
        .filter(TeachingIntervention.course_id == course_id)
        .order_by(TeachingIntervention.id.desc())
        .limit(limit)
        .all()
    )
