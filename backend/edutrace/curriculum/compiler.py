"""自主课程编排（课程编译引擎）。

输入：领域知识图谱（知识单元 + 先修关系）+ 用户学习目标 + 时间预算 + 目标深度 + 偏好
输出：可执行、可调整的课程任务图（教学任务 + 硬性/推荐先修依赖 + 覆盖/时间可行性报告）

编译流程：
  目标识别 -> 目标知识集合 -> 先修闭包 -> 单元转教学任务 -> 时间预算裁剪/拓展 -> 拓扑排序 -> 校验报告
"""
from __future__ import annotations

from typing import Dict, List, Set, Tuple

from sqlalchemy.orm import Session

from ..config import (
    DEPTH_LEVELS,
    DEPTH_ZH,
    LEVEL_TIME_WEIGHTS,
    LEVEL_ZH,
    PRIORITY_WEIGHTS,
    normalize_depth,
)
from ..models import Course, CourseTask, KnowledgeUnit, TaskDependency
from ..utils import dedupe_keep_order, normalize_name, shorten, token_set, tokenize
from .prerequisite import topological_order, transitive_closure

_SYSTEMIC_HINTS = ("系统", "全部", "完整", "全面", "整本", "整门", "全部内容", "所有")
_GENERIC_GOAL_TOKENS = {"数据", "结构", "知识", "课程", "内容", "学习", "掌握", "理论", "方法"}


def _normalize_depth(depth: str) -> str:
    return normalize_depth(depth)


def _goal_relevance(units: List[KnowledgeUnit], goal: str, focus_topics: List[str]) -> Tuple[Set[int], Dict[int, float]]:
    """返回 (初始目标单元集合, 单元相关度得分)。"""
    all_ids = {u.id for u in units}
    if not units:
        return set(), {}

    def unit_text(u: KnowledgeUnit) -> str:
        meta = u.meta or {}
        return " ".join(
            [u.title, " ".join(u.aliases or []), u.description or "", " ".join(meta.get("detail_names", []) or [])] + list(u.learning_objectives or [])
        )

    focus = [f.strip().lower() for f in (focus_topics or []) if f and f.strip()]
    if focus:
        exact_targets: Set[int] = set()
        partial_targets: Set[int] = set()
        text_targets: Set[int] = set()
        scores: Dict[int, float] = {}
        for u in units:
            names = [u.title] + list(u.aliases or [])
            norm_names = {normalize_name(n) for n in names if n}
            exact_hit = sum(1 for f in focus if normalize_name(f) in norm_names)
            partial_hit = sum(
                1 for f in focus if any(f in str(n).lower() for n in names if n)
            )
            txt = unit_text(u).lower()
            text_hit = sum(1 for f in focus if f in txt)
            if exact_hit:
                exact_targets.add(u.id)
                scores[u.id] = 1.0
            elif partial_hit:
                partial_targets.add(u.id)
                scores[u.id] = min(0.9, 0.75 + 0.1 * partial_hit)
            elif text_hit:
                text_targets.add(u.id)
                scores[u.id] = min(0.6, 0.45 + 0.05 * text_hit)
        # 目标匹配优先级：名称/别名精确匹配 > 名称包含 > 描述文本命中
        targets = exact_targets or partial_targets or text_targets
        if targets:
            return targets, scores

    goal_text = (goal or "").strip()
    if not goal_text:
        return all_ids, {u.id: 1.0 for u in units}

    systemic = any(h in goal_text for h in _SYSTEMIC_HINTS)
    tokens = [t for t in tokenize(goal_text) if t not in _GENERIC_GOAL_TOKENS and len(t) >= 1]
    if not tokens or systemic:
        # 系统学习默认覆盖全部知识单元
        return all_ids, {u.id: 1.0 for u in units}

    raw: Dict[int, float] = {}
    for u in units:
        ut = token_set(unit_text(u))
        # 标题完全/部分命中权重更高
        title_bonus = 0.0
        for t in tokens:
            if t and t in u.title:
                title_bonus += 1.5
        overlap = len(ut & set(tokens))
        raw[u.id] = overlap + title_bonus
    max_raw = max(raw.values()) if raw else 0.0
    if max_raw <= 0:
        return all_ids, {u.id: 1.0 for u in units}
    threshold = max(1.0, 0.45 * max_raw)
    targets = {uid for uid, v in raw.items() if v >= threshold and v > 0}
    if not targets:
        # 仅取最高分单元
        best = max(raw, key=lambda k: raw[k])
        targets = {best}
    scores = {uid: max(0.35, min(1.0, raw[uid] / max_raw)) for uid in targets}
    # 为非目标单元保留低相关度
    for u in units:
        scores.setdefault(u.id, max(0.0, min(0.4, raw.get(u.id, 0.0) / max_raw * 0.4)))
    return targets, scores


def _propagate_relevance(units: List[KnowledgeUnit], prereq_map: Dict[int, List[int]], rel: Dict[int, float], targets: Set[int]) -> Dict[int, float]:
    """先修单元继承依赖它的单元的部分相关度。"""
    dependents: Dict[int, List[int]] = {}
    for u, pres in prereq_map.items():
        for p in pres:
            dependents.setdefault(p, []).append(u)
    rel = dict(rel)
    for _ in range(20):
        changed = False
        for u, deps in dependents.items():
            if u in targets:
                continue
            dep_max = max([rel.get(d, 0.0) for d in deps] + [0.0])
            cand = max(rel.get(u, 0.0), 0.65 * dep_max)
            if cand > rel.get(u, 0.0) + 1e-4:
                rel[u] = round(cand, 4)
                changed = True
        if not changed:
            break
    return rel


def _unit_task_minutes(unit: KnowledgeUnit, levels: List[str]) -> Dict[str, int]:
    weights = LEVEL_TIME_WEIGHTS[len(levels)]
    out = {}
    for lv in levels:
        out[lv] = max(4, int(round(unit.estimated_minutes * weights[lv])))
    return out


def _objectives_for_level(unit: KnowledgeUnit, level: str) -> List[str]:
    base = list(unit.learning_objectives or [])
    if level == "understand":
        picked = [o for o in base if any(k in o for k in ("解释", "复述", "识别", "说明"))]
        objs = (picked or base)[:2]
        if not objs:
            objs = [f"能够解释「{unit.title}」的核心含义"]
    elif level == "apply":
        picked = [f"能够将「{unit.title}」应用于新的问题情境"]
        picked += [o for o in base if any(k in o for k in ("运用", "应用", "实例"))][:1]
        objs = dedupe_keep_order(picked)[:2]
    else:
        objs = [
            f"能够分析「{unit.title}」的适用条件、优势与局限",
            f"能够将「{unit.title}」与相关先修知识结合，解决综合问题",
        ]
    return objs[:3]


def compile_course(session: Session, course: Course) -> dict:
    depth = _normalize_depth(course.depth)
    units = session.query(KnowledgeUnit).filter(KnowledgeUnit.course_id == course.id).order_by(KnowledgeUnit.id).all()
    if not units:
        raise ValueError("课程尚未构建知识单元，无法编排课程")
    unit_by_id = {u.id: u for u in units}
    unit_ids = set(unit_by_id)
    prereq_map: Dict[int, List[int]] = {
        u.id: [p for p in (u.prerequisite_unit_ids or []) if p in unit_by_id and p != u.id] for u in units
    }

    # 清理旧任务（支持重新编排）
    old_tasks = session.query(CourseTask).filter(CourseTask.course_id == course.id).all()
    if old_tasks:
        session.query(TaskDependency).filter(TaskDependency.course_id == course.id).delete()
        for t in old_tasks:
            session.delete(t)
        session.flush()

    levels = DEPTH_LEVELS[depth]
    goal = course.goal or ""
    prefs = course.preferences or {}
    focus = prefs.get("focus_topics") or []
    if isinstance(focus, str):
        focus = [x.strip() for x in focus.split(",") if x.strip()]
    theory_pref = (prefs.get("style") or prefs.get("preference") or "").lower()
    budget = int(course.time_budget_minutes or 0) or 240

    initial_targets, rel = _goal_relevance(units, goal, focus)
    rel = _propagate_relevance(units, prereq_map, rel, initial_targets)

    minutes_by_unit: Dict[int, Dict[str, int]] = {u.id: _unit_task_minutes(u, levels) for u in units}
    unit_total_minutes: Dict[int, int] = {uid: sum(m.values()) for uid, m in minutes_by_unit.items()}

    def closure_minutes(target_set: Set[int]) -> Tuple[Set[int], int]:
        req = transitive_closure(target_set, prereq_map)
        return req, sum(unit_total_minutes[u] for u in req)

    targets = set(initial_targets)
    required, total_required = closure_minutes(targets)
    warnings: List[str] = []
    trimmed_targets: List[int] = []
    feasible = True

    # 时间预算不足：优先保留高相关度目标，剔除低相关度目标
    while total_required > budget and len(targets) > 1:
        best_t = None
        best_key = None
        for t in targets:
            nt = targets - {t}
            n_req, n_total = closure_minutes(nt)
            savings = total_required - n_total
            # 相关度低、节省时间多的优先剔除
            key = (rel.get(t, 0.0), -(savings + unit_total_minutes[t]))
            if best_key is None or key < best_key:
                best_key, best_t = key, t
        if best_t is None:
            break
        targets.remove(best_t)
        trimmed_targets.append(best_t)
        required, total_required = closure_minutes(targets)

    if total_required > budget:
        feasible = False
        warnings.append(
            f"时间预算（{budget} 分钟）不足以覆盖完整目标单元，已保留最小可行目标「{unit_by_id[list(targets)[0]].title}」，建议提高时间预算或降低目标深度。"
        )

    # 剩余时间纳入拓展选学（先修已包含在必修集合中的单元）
    remaining = max(0, budget - total_required)
    extension: List[int] = []
    extension_candidates = [u for u in units if u.id not in required]
    extension_candidates.sort(key=lambda u: (-rel.get(u.id, 0.0), unit_total_minutes[u.id], u.id))
    for u in extension_candidates:
        pres = set(prereq_map.get(u.id, []))
        if not pres.issubset(required):
            continue
        cost = unit_total_minutes[u.id]
        if cost <= remaining:
            extension.append(u.id)
            remaining -= cost

    included_ids = list(required) + extension

    # 拓扑排序 + 环处理
    def sort_priority(uid: int):
        u = unit_by_id[uid]
        has_app = 0 if "application" in (u.assessment_capabilities or []) else 1
        if theory_pref in ("practice_first", "case_first", "案例优先", "实践优先"):
            return (has_app, -round(rel.get(uid, 0.0), 2), u.difficulty, uid)
        return (-round(rel.get(uid, 0.0), 2), has_app if theory_pref == "balanced" else 0, u.difficulty, uid)

    order_ids, broken_edges = topological_order(included_ids, prereq_map, priority=sort_priority)
    if broken_edges:
        warnings.append(f"检测到 {len(broken_edges)} 条循环先修关系，已按最弱约束转换为推荐顺序并打破环路。")

    included_set = set(order_ids)
    extension_set = set(extension)
    category_by_unit: Dict[int, str] = {}
    for uid in order_ids:
        if uid in targets:
            category_by_unit[uid] = "core"
        elif uid in required:
            category_by_unit[uid] = "prerequisite"
        else:
            category_by_unit[uid] = "extension"

    rel_by_task: Dict[int, float] = {}
    task_rows: List[CourseTask] = []
    task_meta_by_unit: Dict[int, List[CourseTask]] = {}
    order_index = 0
    for uid in order_ids:
        unit = unit_by_id[uid]
        category = category_by_unit[uid]
        for lv in levels:
            objectives = _objectives_for_level(unit, lv)
            title = f"{unit.title}（{LEVEL_ZH[lv]}）" if len(levels) > 1 else unit.title
            task = CourseTask(
                course_id=course.id,
                unit_id=unit.id,
                title=title,
                level=lv,
                objectives=objectives,
                order_index=order_index,
                estimated_minutes=minutes_by_unit[uid][lv],
                category=category,
                status="not_started",
                meta={
                    "unit_title": unit.title,
                    "level_zh": LEVEL_ZH[lv],
                    "category_zh": {"core": "核心必学", "prerequisite": "前置必学", "extension": "拓展选学"}[category],
                    "relevance": round(rel.get(uid, 0.0), 4),
                    "knowledge_refs": unit.knowledge_refs,
                    "source_refs": unit.source_refs,
                    "detail_names": (unit.meta or {}).get("detail_names", []),
                    "difficulty": unit.difficulty,
                },
            )
            session.add(task)
            session.flush()
            task_rows.append(task)
            task_meta_by_unit.setdefault(uid, []).append(task)
            rel_by_task[task.id] = float(rel.get(uid, 0.0))
            order_index += 1

    # 依赖关系：同单元层级顺序 + 跨单元先修（指向先修单元最后一个任务）
    dep_count = 0
    for uid, tasks in task_meta_by_unit.items():
        for i in range(1, len(tasks)):
            session.add(
                TaskDependency(course_id=course.id, task_id=tasks[i].id, depends_on_task_id=tasks[i - 1].id, dep_type="hard")
            )
            dep_count += 1
        for p in prereq_map.get(uid, []):
            if p not in included_set:
                continue
            pre_tasks = task_meta_by_unit.get(p)
            if not pre_tasks:
                continue
            # 先修单元的最后一个任务完成后，才进入本单元第一个任务
            dep_type = "hard"
            weight = (unit_by_id[uid].meta or {}).get("prereq_weights", {}).get(str(p), 1.0)
            if weight < 0.6:
                dep_type = "recommended"
            session.add(
                TaskDependency(
                    course_id=course.id,
                    task_id=tasks[0].id,
                    depends_on_task_id=pre_tasks[-1].id,
                    dep_type=dep_type,
                )
            )
            dep_count += 1
    session.flush()

    # 覆盖度/先修覆盖率
    initial_set = set(initial_targets)
    target_coverage = len(targets & initial_set) / max(1, len(initial_set))
    prereq_checks = 0
    prereq_ok = 0
    for uid in included_set:
        for p in prereq_map.get(uid, []):
            prereq_checks += 1
            if p in included_set:
                prereq_ok += 1
    prerequisite_coverage = prereq_ok / prereq_checks if prereq_checks else 1.0
    total_minutes = sum(t.estimated_minutes for t in task_rows)
    core_minutes = sum(t.estimated_minutes for t in task_rows if t.category == "core")
    prereq_minutes = sum(t.estimated_minutes for t in task_rows if t.category == "prerequisite")
    ext_minutes = sum(t.estimated_minutes for t in task_rows if t.category == "extension")

    if trimmed_targets:
        names = "、".join(unit_by_id[u].title for u in trimmed_targets[:5])
        warnings.append(f"受时间预算限制，以下目标单元未纳入本次课程：{names}。")
    if total_minutes > budget:
        feasible = False
    if not feasible and not warnings:
        warnings.append("课程总时长超出预算，已生成为精简/导学方案。")

    excluded = []
    for u in units:
        if u.id not in included_set:
            excluded.append(
                {
                    "unit_id": u.id,
                    "title": u.title,
                    "reason": "时间预算不足" if u.id in initial_set or u.id in trimmed_targets else "拓展内容未纳入",
                    "estimated_minutes": unit_total_minutes[u.id],
                }
            )

    report = {
        "goal": goal,
        "depth": depth,
        "depth_zh": DEPTH_ZH[depth],
        "levels": levels,
        "budget_minutes": budget,
        "total_estimated_minutes": total_minutes,
        "core_minutes": core_minutes,
        "prerequisite_minutes": prereq_minutes,
        "extension_minutes": ext_minutes,
        "task_count": len(task_rows),
        "included_units": [
            {
                "unit_id": uid,
                "title": unit_by_id[uid].title,
                "category": category_by_unit[uid],
                "relevance": round(rel.get(uid, 0.0), 4),
                "estimated_minutes": unit_total_minutes[uid],
                "prerequisites": [unit_by_id[p].title for p in prereq_map.get(uid, []) if p in included_set],
            }
            for uid in order_ids
        ],
        "target_unit_titles": [unit_by_id[u].title for u in targets],
        "initial_target_unit_titles": [unit_by_id[u].title for u in initial_targets],
        "trimmed_target_unit_titles": [unit_by_id[u].title for u in trimmed_targets],
        "excluded_units": excluded,
        "coverage_rate": round(target_coverage, 4),
        "prerequisite_coverage": round(prerequisite_coverage, 4),
        "cycles_broken": [{"unit": unit_by_id[u].title, "dependency": unit_by_id[p].title} for u, p in broken_edges],
        "feasible": bool(feasible),
        "warnings": warnings,
        "task_dependency_count": dep_count,
        "priority_weights": PRIORITY_WEIGHTS,
    }

    # 更新单元元信息
    for u in units:
        meta = dict(u.meta or {})
        meta["goal_relevance"] = round(rel.get(u.id, 0.0), 4)
        meta["last_category"] = category_by_unit.get(u.id, "excluded")
        u.meta = meta

    course.meta = {**(course.meta or {}), "compile_report": report}
    course.status = "ready"
    session.flush()
    return report
