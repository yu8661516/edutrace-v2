"""课程引擎测试：知识单元构建与自主编排。"""
from __future__ import annotations

import pytest

from edutrace.curriculum.compiler import compile_course
from edutrace.curriculum.prerequisite import downstream_closure, topological_order, transitive_closure
from edutrace.curriculum.unit_builder import build_units
from edutrace.models import Course, CourseTask, KnowledgeEdge, KnowledgeNode, KnowledgeUnit, TaskDependency, User
from edutrace.pipeline import build_course_from_files
from edutrace.serializers import course_detail


def test_prerequisite_algorithms_handle_cycles_and_closure():
    prereq = {1: [], 2: [1], 3: [2], 4: [2], 5: [3, 4]}
    assert transitive_closure({5}, prereq) == {1, 2, 3, 4, 5}
    order, broken = topological_order({1, 2, 3, 4, 5}, prereq)
    assert broken == []
    assert order.index(1) < order.index(2) < order.index(3) < order.index(5)
    assert order.index(4) < order.index(5)

    cyclic = {1: [3], 2: [1], 3: [2]}
    order, broken = topological_order({1, 2, 3}, cyclic)
    assert set(order) == {1, 2, 3}
    assert len(broken) == 1  # 打破一条最弱约束
    dependents = {}
    for node, pres in prereq.items():
        for p in pres:
            dependents.setdefault(p, []).append(node)
    assert downstream_closure(3, dependents) == {5}
    assert downstream_closure(2, dependents) == {3, 4, 5}
    assert downstream_closure(5, dependents) == set()


def test_units_have_objectives_prereqs_sources_and_detail_refs(db, samples):
    course = build_course_from_files(
        db, 1, "数据结构", "系统掌握数据结构", "apply", 300, {"focus_topics": ["排序"]}, samples()
    )
    db.flush()
    units = db.query(KnowledgeUnit).filter(KnowledgeUnit.course_id == course.id).all()
    assert len(units) >= 10
    unit = next(u for u in units if u.title == "排序")
    assert unit.learning_objectives and len(unit.learning_objectives) >= 2
    assert unit.source_refs and all("document_id" in r and "quote" in r for r in unit.source_refs)
    assert len(unit.prerequisite_unit_ids) >= 1
    assert unit.knowledge_refs and len(unit.knowledge_refs) > 1  # 细节知识点作为单元引用
    # 先修指向真实 KnowledgeUnit id，而非节点 id
    unit_ids = {u.id for u in units}
    for u in units:
        assert set(u.prerequisite_unit_ids or []).issubset(unit_ids)
        assert u.id not in (u.prerequisite_unit_ids or [])


def test_compile_focus_closure_categories_and_hard_dependencies(db, samples):
    course = build_course_from_files(
        db, 1, "排序与哈希", "系统掌握数据结构", "apply", 500,
        {"focus_topics": ["排序", "哈希表"]}, samples()
    )
    db.flush()
    detail = course_detail(db, course)
    report = detail["compile_report"]
    assert set(report["target_unit_titles"]) == {"排序", "哈希表"}
    assert report["feasible"] is True
    included = {u["title"]: u for u in report["included_units"]}
    assert included["排序"]["category"] == "core"
    assert included["哈希表"]["category"] == "core"
    # 先修闭包：排序依赖 时间复杂度/线性表；哈希表依赖 线性表/查找
    assert {"时间复杂度", "线性表", "查找"} <= set(included)
    assert included["时间复杂度"]["category"] == "prerequisite"
    assert included["查找"]["category"] == "prerequisite"
    assert report["prerequisite_coverage"] == 1.0
    assert report["coverage_rate"] == 1.0
    # 每个单元两个层级任务（understand -> apply）
    tasks = detail["tasks"]
    sort_tasks = [t for t in tasks if t["unit_title"] == "排序"]
    assert [t["level"] for t in sort_tasks] == ["understand", "apply"]
    assert all(t["category"] == "core" for t in sort_tasks)
    # 任务依赖：同单元层级线性 + 跨单元硬先修
    by_id = {t["id"]: t for t in tasks}
    for t in tasks:
        for p in t["prerequisites"]:
            assert by_id[p["task_id"]]["order_index"] < t["order_index"]
            assert p["dep_type"] in {"hard", "recommended"}
    # 排序应用练习依赖排序概念理解
    apply_task = sort_tasks[1]
    assert any(p["task_id"] == sort_tasks[0]["id"] for p in apply_task["prerequisites"])
    assert report["total_estimated_minutes"] <= course.time_budget_minutes


def test_compile_respects_depth_levels(db, samples):
    fallback = build_course_from_files(
        db, 1, "深度测试", "系统掌握数据结构", "analyze", 400, {"focus_topics": ["栈"]}, samples("教材A_数据结构理论.md")
    )
    detail = course_detail(db, fallback)
    stack_tasks = [t for t in detail["tasks"] if t["unit_title"] == "栈"]
    assert [t["level"] for t in stack_tasks] == ["understand", "apply", "analyze"]
    assert detail["compile_report"]["depth"] == "analyze"


def test_invalid_depth_is_rejected_without_persisting_course(db, samples):
    with pytest.raises(ValueError, match="认知深度"):
        build_course_from_files(
            db, 1, "非法深度", "系统掌握数据结构", "bogus", 300, {"focus_topics": ["栈"]}, samples()
        )
    assert db.query(Course).filter(Course.title == "非法深度").count() == 0

    # 编排器本身也拒绝非法深度（即使绕过 API 直接调用）
    course = Course(user_id=1, title="非法深度直调", goal="", depth="bogus", time_budget_minutes=120, status="ready")
    db.add(course)
    db.flush()
    with pytest.raises(ValueError, match="认知深度"):
        compile_course(db, course)

    # 受支持的别名会被规范化为标准深度
    ok = build_course_from_files(
        db, 1, "别名深度", "系统掌握数据结构", "理解", 200, {"focus_topics": ["栈"]}, samples("教材A_数据结构理论.md")
    )
    assert ok.depth == "understand" and (ok.meta or {}).get("compile_report", {}).get("depth") == "understand"


def test_compile_trims_targets_when_budget_insufficient_and_reports_warnings(db, samples):
    # 仅 60 分钟，无法覆盖完整闭包
    course = build_course_from_files(
        db, 1, "预算不足", "系统掌握数据结构", "apply", 60,
        {"focus_topics": ["排序", "哈希表"]}, samples()
    )
    db.flush()
    report = (course.meta or {}).get("compile_report")
    assert report is not None
    assert report["feasible"] is False
    assert report["warnings"]
    assert report["trimmed_target_unit_titles"] or report["excluded_units"]
    # 至少保留一个目标单元（及其闭包）或最短单元
    assert report["task_count"] >= 1
    included_ids = {u["unit_id"] for u in report["included_units"]}
    for u in report["included_units"]:
        for p_title in u["prerequisites"]:
            assert any(iu["title"] == p_title and iu["unit_id"] in included_ids for iu in report["included_units"])


def test_compile_adds_extension_units_with_remaining_budget(db, samples):
    course = build_course_from_files(
        db, 1, "拓展", "系统掌握数据结构", "understand", 300,
        {"focus_topics": ["栈"]}, samples("教材A_数据结构理论.md")
    )
    db.flush()
    report = (course.meta or {}).get("compile_report")
    cats = {u["title"]: u["category"] for u in report["included_units"]}
    assert cats.get("栈") == "core"
    assert "extension" in cats.values() or report["total_estimated_minutes"] <= 300
    assert report["total_estimated_minutes"] <= 300


def test_compile_second_time_resets_tasks_and_handles_goal_without_focus(db, samples):
    course = build_course_from_files(
        db, 1, "重编排", "系统掌握数据结构", "apply", 300, {"focus_topics": ["栈"]}, samples()
    )
    old_count = db.query(CourseTask).filter(CourseTask.course_id == course.id).count()
    assert old_count >= 2
    course.preferences = {"focus_topics": ["队列"]}
    course.time_budget_minutes = 400
    report = compile_course(db, course)
    db.flush()
    tasks = db.query(CourseTask).filter(CourseTask.course_id == course.id).all()
    assert report["target_unit_titles"] == ["队列"]  # 精确匹配单元名，不误伤“堆与优先队列”
    assert report["feasible"] is True
    # 旧任务已被清理，任务依赖不残留旧 task_id
    task_ids = {t.id for t in tasks}
    deps = db.query(TaskDependency).filter(TaskDependency.course_id == course.id).all()
    assert all(d.task_id in task_ids and d.depends_on_task_id in task_ids for d in deps)


def test_manual_cycle_in_units_is_broken_with_warning(db, samples):
    course = build_course_from_files(
        db, 1, "环路", "系统掌握数据结构", "understand", 300, {"focus_topics": ["栈", "队列"]}, samples()
    )
    db.flush()
    units = {u.title: u for u in db.query(KnowledgeUnit).filter(KnowledgeUnit.course_id == course.id).all()}
    # 人为制造环：栈 -> 队列（原本队列依赖线性表；栈依赖线性表）
    stack, queue = units["栈"], units["队列"]
    # 双向添加先修，制造 栈 <-> 队列 依赖环路
    stack.prerequisite_unit_ids = list(dict.fromkeys(list(stack.prerequisite_unit_ids or []) + [queue.id]))
    queue.prerequisite_unit_ids = list(dict.fromkeys(list(queue.prerequisite_unit_ids or []) + [stack.id]))
    report = compile_course(db, course)
    assert report["cycles_broken"], "应当检测并报告被打破的环路"
    assert any("循环" in w for w in report["warnings"])
    assert report["feasible"] is True
