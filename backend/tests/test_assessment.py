"""教学评价引擎测试：题目生成、质量门禁与多种评价器。"""
from __future__ import annotations

import pytest

from edutrace.assessment.evaluators import evaluate_assessment
from edutrace.assessment.generator import generate_assessment, public_question, quality_gate
from edutrace.models import Assessment, Course, CourseTask, KnowledgeUnit


def test_quality_gate_rejects_bad_questions():
    bad_choice = Assessment(
        question_type="single_choice", prompt="以下哪项正确？",
        options=[{"key": "A", "text": "甲"}, {"key": "A", "text": "甲"}],
        answer={"key": "C"}, rubric=[], knowledge_refs=[],
    )
    result = quality_gate(bad_choice)
    assert result["passed"] is False
    assert any("重复" in i for i in result["issues"])
    assert any("正确答案" in i for i in result["issues"])
    assert any("知识" in i for i in result["issues"])

    bad_open = Assessment(question_type="short_answer", prompt="请说明你的理解。", options=[],
                          answer={}, rubric=[], knowledge_refs=[1], evaluator_type="rubric")
    r2 = quality_gate(bad_open)
    assert r2["passed"] is False and any("评分细则" in i for i in r2["issues"])

    bad_fill = Assessment(question_type="fill_blank", prompt="请填写核心概念的名称。", options=[],
                          answer={"accepted": []}, rubric=[], knowledge_refs=[1], evaluator_type="fill_blank")
    assert quality_gate(bad_fill)["passed"] is False


def test_evaluators_objective_fill_numeric_and_rubric():
    obj = Assessment(id=1, unit_id=10, course_id=1, task_id=1, question_type="single_choice",
                     prompt="选择正确的一项。", options=[{"key": "A", "text": "甲"}, {"key": "B", "text": "乙"}],
                     answer={"key": "B"}, rubric=[], knowledge_refs=[10], evaluator_type="objective", meta={"dimension": "understand"})
    ok = evaluate_assessment(obj, "B")
    assert ok["score"] == 1.0 and ok["result"] == "correct" and ok["evidence_strength"] == 1.0
    assert ok["knowledge_evidence"][0]["dimension"] == "understand"
    wrong = evaluate_assessment(obj, "A. 甲")
    assert wrong["score"] == 0.0 and wrong["result"] == "incorrect"
    assert wrong["error_candidates"] and wrong["requires_review"] is False

    fb = Assessment(id=2, unit_id=10, course_id=1, task_id=1, question_type="fill_blank",
                    prompt="请填写术语。", options=[], answer={"accepted": ["哈希表", "散列表"]},
                    rubric=[], knowledge_refs=[10], evaluator_type="fill_blank", meta={"dimension": "remember"})
    assert evaluate_assessment(fb, "散列表")["score"] == 1.0
    assert evaluate_assessment(fb, "哈希表。")["score"] == 1.0
    assert evaluate_assessment(fb, "链表")["score"] == 0.0

    num = Assessment(id=3, unit_id=10, course_id=1, task_id=1, question_type="numeric",
                     prompt="计算负载因子。", options=[], answer={"value": 0.75, "tolerance": 0.01},
                     rubric=[], knowledge_refs=[10], evaluator_type="numeric", meta={"dimension": "apply"})
    assert evaluate_assessment(num, "0.75")["score"] == 1.0
    assert evaluate_assessment(num, "答案是 0.74")["score"] == 1.0
    assert evaluate_assessment(num, "0.7")["score"] == 0.0

    open_q = Assessment(
        id=4, unit_id=10, course_id=1, task_id=1, question_type="short_answer",
        prompt="说明该数据结构的特点。", options=[], answer={"reference": "核心特点"},
        rubric=[
            {"id": "c1", "description": f"提及核心概念", "weight": 0.5, "type": "any_keyword", "keywords": ["哈希表", "散列表"]},
            {"id": "c2", "description": "说明冲突处理", "weight": 0.5, "type": "any_keyword", "keywords": ["冲突", "链表"]},
        ],
        knowledge_refs=[10], evaluator_type="rubric", meta={"dimension": "apply"},
    )
    good = evaluate_assessment(open_q, "哈希表通过哈希函数映射位置，发生冲突时可以用链表法解决。")
    assert good["result"] == "correct" and good["score"] >= 0.9 and good["grading_method"] == "rubric_keyword"
    assert good["evidence_strength"] < 1.0  # 规则评分可信度低于客观题
    partial = evaluate_assessment(open_q, "哈希表就是用来快速查找的。")
    assert partial["result"] == "partial" and 0.3 <= partial["score"] < 0.8
    assert partial["requires_review"] is True
    empty = evaluate_assessment(open_q, "不会")
    assert empty["score"] <= 0.2 and empty["result"] == "incorrect"

    overlap_q = Assessment(
        id=5, unit_id=10, course_id=1, task_id=1, question_type="short_answer",
        prompt="解释概念。", options=[], answer={},
        rubric=[{"id": "c1", "description": "覆盖核心描述", "weight": 1.0, "type": "overlap",
                 "reference_text": "栈是一种只允许在一端进行插入和删除操作的线性表，遵循后进先出原则。", "threshold": 0.18}],
        knowledge_refs=[10], evaluator_type="rubric", meta={"dimension": "analyze"},
    )
    good_overlap = evaluate_assessment(overlap_q, "栈是只允许在一端插入和删除的线性表，遵循后进先出原则")
    poor_overlap = evaluate_assessment(overlap_q, "它是一种数据结构，可以用来存东西")
    assert good_overlap["score"] > poor_overlap["score"]


def test_generated_questions_pass_quality_gate_for_all_levels(db, samples):
    from edutrace.pipeline import build_course_from_files

    course = build_course_from_files(
        db, 1, "评价生成", "系统掌握数据结构", "analyze", 320,
        {"focus_topics": ["栈"]}, samples("教材A_数据结构理论.md")
    )
    db.flush()
    tasks = db.query(CourseTask).filter(CourseTask.course_id == course.id).order_by(CourseTask.order_index).all()
    seen_types = set()
    for task in tasks:
        unit = db.get(KnowledgeUnit, task.unit_id)
        for _ in range(2):
            a = generate_assessment(db, course, task, unit)
            assert a.quality["passed"], (task.level, a.question_type, a.quality)
            assert a.knowledge_refs and a.knowledge_refs[0] == unit.id
            assert a.meta.get("source_refs")
            assert a.evaluator_type
            seen_types.add(a.question_type)
            view = public_question(a)
            assert "answer" not in view and "rubric" not in view
    assert {"single_choice", "short_answer"} <= seen_types

    # 当课程只有一个知识单元时，多选题缺少干扰项，自动降级为填空题并同样通过质量门禁
    unit_db = db.query(KnowledgeUnit).filter_by(course_id=course.id, title="栈").first()
    solo_course = Course(user_id=1, title="单单元课程", goal="", depth="understand", time_budget_minutes=60, status="ready")
    db.add(solo_course)
    db.flush()
    solo_task = CourseTask(course_id=solo_course.id, unit_id=unit_db.id, title=unit_db.title, level="understand",
                           objectives=unit_db.learning_objectives, estimated_minutes=20, category="core", meta={"unit_title": "栈"})
    db.add(solo_task)
    db.flush()
    solo_q = generate_assessment(db, solo_course, solo_task, unit_db)
    assert solo_q.question_type == "fill_blank"
    assert solo_q.quality["passed"] is True
    assert "栈" in solo_q.answer["accepted"]
