"""课程引擎评测：自主编排 vs 教材目录顺序基线 / 目标直选（忽略先修）基线。

指标：
  - 目标覆盖率：学习目标（focus_topics）对应单元被纳入课程的比例；
  - 先修违规率：纳入单元中，其先修单元未被纳入或排在其后的先修检查占比（越低越好）；
  - 先修闭包完整率：所有先修均被纳入且排在前面的单元占比；
  - 时间偏差：|预计总时长 - 预算| / 预算；可行性：总时长 <= 预算。

三个编排器共享同一份知识单元目录（同一图谱、同一先修关系、同一任务时长口径），
仅选择/排序策略不同：
  B0_TOC      教材目录顺序：按目录顺序依次纳入单元直至预算用尽，不看目标与先修闭包；
  B1_GREEDY   目标直选：先纳入目标单元，再按目录顺序填充剩余预算，不补先修闭包；
  Ours        自主编排：目标识别 -> 先修闭包 -> 预算裁剪 -> 拓扑排序 -> 拓展选学。
"""
from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Dict, List, Optional, Set

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from ..config import DEPTH_LEVELS, LEVEL_TIME_WEIGHTS, SAMPLE_DIR
from ..curriculum.compiler import compile_course
from ..models import Base, Course, KnowledgeUnit, User
from ..pipeline import build_course_from_files
from .db_utils import close_eval_session, make_eval_session
from .metrics import mean, safe_div

CORPUS_FILES = ["教材A_数据结构理论.md", "教材B_数据结构实践.md", "教材C_数据结构进阶.md"]

SCENARIOS = [
    {"id": "S1", "name": "排序入门", "focus": ["排序"], "depth": "apply", "budget": 240,
     "goal": "系统掌握排序方法并能应用"},
    {"id": "S2", "name": "排序与哈希综合", "focus": ["排序", "哈希表"], "depth": "apply", "budget": 500,
     "goal": "掌握排序与哈希表并应用于问题求解"},
    {"id": "S3", "name": "查找进阶分析", "focus": ["查找"], "depth": "analyze", "budget": 420,
     "goal": "深入分析查找算法的适用条件与效率"},
    {"id": "S4", "name": "图与最短路径", "focus": ["图", "最短路径"], "depth": "apply", "budget": 480,
     "goal": "掌握图的表示、遍历与最短路径算法"},
    {"id": "S5", "name": "紧凑预算聚焦哈希表", "focus": ["哈希表"], "depth": "understand", "budget": 220,
     "goal": "理解哈希表的核心概念"},
    {"id": "S6", "name": "全课程系统学习", "focus": [], "depth": "understand", "budget": 900,
     "goal": "系统学习数据结构全部知识"},
]


def _catalog(session: Session, course_id: int) -> List[dict]:
    units = session.query(KnowledgeUnit).filter(KnowledgeUnit.course_id == course_id).order_by(KnowledgeUnit.id).all()
    return [
        {
            "id": u.id,
            "title": u.title,
            "prereqs": [p for p in (u.prerequisite_unit_ids or []) if p != u.id],
            "estimated_minutes": u.estimated_minutes,
        }
        for u in units
    ]


def _unit_total(unit: dict, depth: str) -> int:
    levels = DEPTH_LEVELS[depth]
    weights = LEVEL_TIME_WEIGHTS[len(levels)]
    return sum(max(4, int(round(unit["estimated_minutes"] * weights[lv]))) for lv in levels)


def _target_ids(catalog: List[dict], focus: List[str]) -> Set[int]:
    if not focus:
        return {u["id"] for u in catalog}
    focus_norm = {f.strip().lower() for f in focus if f and f.strip()}
    exact = {u["id"] for u in catalog if u["title"].strip().lower() in focus_norm}
    if exact:
        return exact
    partial = {u["id"] for u in catalog if any(f in u["title"].lower() for f in focus_norm)}
    return partial or {u["id"] for u in catalog}


def _evaluate_plan(order: List[int], catalog_by_id: Dict[int, dict], target_ids: Set[int], depth: str, budget: int) -> dict:
    included = set(order)
    total_minutes = sum(_unit_total(catalog_by_id[uid], depth) for uid in order)
    checks = 0
    violations = 0
    closure_units = 0
    for pos, uid in enumerate(order):
        prereqs = catalog_by_id[uid]["prereqs"]
        unit_ok = True
        for p in prereqs:
            checks += 1
            p_pos = order.index(p) if p in included else None
            if p_pos is None or p_pos > pos:
                violations += 1
                unit_ok = False
        if unit_ok:
            closure_units += 1
    covered_targets = len(included & target_ids)
    return {
        "included_titles": [catalog_by_id[u]["title"] for u in order],
        "included_count": len(order),
        "target_count": len(target_ids),
        "targets_covered": covered_targets,
        "goal_coverage": round(safe_div(covered_targets, len(target_ids)), 4),
        "prereq_checks": checks,
        "prereq_violations": violations,
        "prereq_violation_rate": round(safe_div(violations, checks), 4),
        "prereq_closure_rate": round(safe_div(closure_units, len(order)), 4),
        "total_minutes": total_minutes,
        "time_deviation": round(abs(total_minutes - budget) / budget, 4),
        "feasible": total_minutes <= budget,
    }


def _plan_toc(catalog: List[dict], target_ids: Set[int], depth: str, budget: int) -> List[int]:
    order, used = [], 0
    for u in catalog:
        cost = _unit_total(u, depth)
        if used + cost <= budget:
            order.append(u["id"])
            used += cost
    return order


def _plan_greedy(catalog: List[dict], target_ids: Set[int], depth: str, budget: int) -> List[int]:
    order, used = [], 0
    for u in [u for u in catalog if u["id"] in target_ids] + [u for u in catalog if u["id"] not in target_ids]:
        cost = _unit_total(u, depth)
        if used + cost <= budget:
            order.append(u["id"])
            used += cost
    return order


def _plan_ours(session: Session, course: Course, catalog: List[dict], scenario: dict) -> dict:
    # 复用已构建好知识单元的目录课程，仅改变目标/深度/预算/偏好后重新编排
    course.goal = scenario["goal"]
    course.depth = scenario["depth"]
    course.time_budget_minutes = scenario["budget"]
    course.preferences = {"focus_topics": scenario["focus"], "style": "balanced"}
    session.flush()
    report = compile_course(session, course)
    title_to_id = {u["title"]: u["id"] for u in catalog}
    order = [title_to_id[u["title"]] for u in report["included_units"]]
    cats = {u["title"]: u["category"] for u in report["included_units"]}
    depth = scenario["depth"]
    # 预算可行性以编译器报告的 feasible 与总时长双重核对
    feasible = report["feasible"] and report["total_estimated_minutes"] <= scenario["budget"]
    categories = {"core": 0, "prerequisite": 0, "extension": 0}
    for c in cats.values():
        categories[c] = categories.get(c, 0) + 1
    return {
        "order": order,
        "budget_ok": feasible,
        "categories": categories,
        "compile_coverage_rate": report["coverage_rate"],
        "compile_prereq_coverage": report["prerequisite_coverage"],
        "warnings": report["warnings"],
        "one_shot": True,
    }


def run_curriculum_evaluation() -> dict:
    session, engine, tmp = make_eval_session("edutrace_eval_cur_")
    try:
        session.add(User(id=1, name="eval"))
        session.flush()
        files = [{"filename": n, "content": (SAMPLE_DIR / n).read_bytes()} for n in CORPUS_FILES]
        base = build_course_from_files(
            session, 1, "评测目录构建", "系统学习数据结构", "understand", 600,
            {"focus_topics": ["时间复杂度"]}, files,
        )
        session.flush()
        catalog = _catalog(session, base.id)
        catalog_by_id = {u["id"]: u for u in catalog}
        rows = []
        for sc in SCENARIOS:
            target_ids = _target_ids(catalog, sc["focus"])
            depth, budget = sc["depth"], sc["budget"]
            plans = {
                "B0_TOC": _plan_toc(catalog, target_ids, depth, budget),
                "B1_GREEDY": _plan_greedy(catalog, target_ids, depth, budget),
            }
            ours_plan = _plan_ours(session, base, catalog, sc)
            plans["Ours"] = ours_plan["order"]
            metrics = {k: _evaluate_plan(order, catalog_by_id, target_ids, depth, budget) for k, order in plans.items()}
            # 编译器的可行性约束（硬性时间预算）
            metrics["Ours"]["feasible"] = bool(metrics["Ours"]["feasible"] and ours_plan["budget_ok"])
            metrics["Ours"]["categories"] = ours_plan["categories"]
            metrics["Ours"]["warnings"] = ours_plan["warnings"]
            rows.append(
                {
                    "scenario": {k: sc[k] for k in ("id", "name", "focus", "depth", "budget", "goal")},
                    "target_titles": [catalog_by_id[t]["title"] for t in target_ids],
                    "systems": metrics,
                }
            )
    finally:
        close_eval_session(session, engine, tmp)

    systems = ["B0_TOC", "B1_GREEDY", "Ours"]
    summary = {}
    for sysname in systems:
        ms = [r["systems"][sysname] for r in rows]
        summary[sysname] = {
            "mean_goal_coverage": round(mean(m["goal_coverage"] for m in ms), 4),
            "mean_prereq_violation_rate": round(mean(m["prereq_violation_rate"] for m in ms), 4),
            "mean_prereq_closure_rate": round(mean(m["prereq_closure_rate"] for m in ms), 4),
            "mean_time_deviation": round(mean(m["time_deviation"] for m in ms), 4),
            "feasible_rate": round(mean(1.0 if m["feasible"] else 0.0 for m in ms), 4),
            "total_prereq_violations": sum(m["prereq_violations"] for m in ms),
        }
    table = []
    sys_label = {"B0_TOC": "B0 教材目录顺序", "B1_GREEDY": "B1 目标直选(忽略先修)", "Ours": "Ours 自主编排(先修闭包+拓扑)"}
    for sysname in systems:
        s = summary[sysname]
        table.append(
            {
                "key": sysname,
                "name": sys_label[sysname],
                "平均目标覆盖率": s["mean_goal_coverage"],
                "平均先修违规率": s["mean_prereq_violation_rate"],
                "平均先修闭包完整率": s["mean_prereq_closure_rate"],
                "平均时间偏差": s["mean_time_deviation"],
                "预算可行率": s["feasible_rate"],
                "先修违规总数": s["total_prereq_violations"],
            }
        )
    return {
        "catalog": [{"id": u["id"], "title": u["title"], "prereqs": [catalog_by_id[p]["title"] for p in u["prereqs"] if p in catalog_by_id], "estimated_minutes": u["estimated_minutes"]} for u in catalog],
        "scenarios": rows,
        "summary": summary,
        "table": table,
    }
