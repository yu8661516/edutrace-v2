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
                     prompt="选择正确的一项。",
                     options=[{"key": "A", "text": "甲", "error_type": "concept_confusion"},
                              {"key": "B", "text": "乙"}],
                     answer={"key": "B"}, rubric=[], knowledge_refs=[10], evaluator_type="objective", meta={"dimension": "understand"})
    ok = evaluate_assessment(obj, "B")
    assert ok["score"] == 1.0 and ok["result"] == "correct" and ok["evidence_strength"] == 1.0
    assert ok["knowledge_evidence"][0]["dimension"] == "understand"
    wrong = evaluate_assessment(obj, "A. 甲")
    assert wrong["score"] == 0.0 and wrong["result"] == "incorrect"
    assert wrong["error_candidates"] and wrong["requires_review"] is False
    # 干扰项带错因标签时：评分反馈说明错因，证据候选沿用该错因类型
    assert wrong["chosen_error_type"] == "concept_confusion"
    assert "混淆" in wrong["feedback"] and wrong["error_candidates"][0]["type"] == "concept_confusion"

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
            # 选项只下发 key/text，error_type 等命题元数据不得暴露给学生
            assert all(set(o.keys()) == {"key", "text"} for o in view["options"])
    assert "single_choice" in seen_types
    assert all(t in {"single_choice", "fill_blank", "short_answer", "numeric"} for t in seen_types)

    # 只有一个知识单元时，仍能利用本单元的误区/示例/前提构造带干扰项的选择题（不再依赖其它单元定义凑选项）
    unit_db = db.query(KnowledgeUnit).filter_by(course_id=course.id, title="栈").first()
    solo_course = Course(user_id=1, title="单单元课程", goal="", depth="understand", time_budget_minutes=60, status="ready")
    db.add(solo_course)
    db.flush()
    solo_task = CourseTask(course_id=solo_course.id, unit_id=unit_db.id, title=unit_db.title, level="understand",
                           objectives=unit_db.learning_objectives, estimated_minutes=20, category="core", meta={"unit_title": "栈"})
    db.add(solo_task)
    db.flush()
    solo_q = generate_assessment(db, solo_course, solo_task, unit_db)
    assert solo_q.question_type == "single_choice"
    assert solo_q.quality["passed"] is True
    solo_opt_keys = {o["key"] for o in solo_q.options}
    assert solo_q.answer["key"] in solo_opt_keys and len(solo_opt_keys) >= 2
    assert (solo_q.meta or {}).get("question_style") in {"misconception_detect", "condition", "fact_choice", "misconception_correct"}
    assert solo_q.prompt != "下列关于「栈」的描述，哪一项最准确？"


def _task_for_unit(db, course, title, level):
    for t in db.query(CourseTask).filter(CourseTask.course_id == course.id).all():
        u = db.get(KnowledgeUnit, t.unit_id)
        if u is not None and u.title == title and t.level == level:
            return t, u
    raise AssertionError(f"task for {title}/{level} not found")


def test_choice_questions_link_conditions_misconceptions_examples_and_prereqs(db, samples):
    """选择题不再是「从多个正确概念解释里挑定义」，而是考前提、误区、示例、先修联系与辨析。"""
    from edutrace.pipeline import build_course_from_files

    course = build_course_from_files(
        db, 1, "评价题型", "系统掌握数据结构", "analyze", 420,
        {"focus_topics": ["栈", "查找"]}, samples()
    )
    db.flush()

    # 栈：理解/应用/分析各生成多道，检查多样性与选项结构
    styles, prompts = set(), set()
    for level in ("understand", "apply", "analyze"):
        task, unit = _task_for_unit(db, course, "栈", level)
        for _ in range(4):
            a = generate_assessment(db, course, task, unit)
            assert a.quality["passed"], (level, a.quality, a.prompt)
            assert a.question_type == "single_choice"
            style = (a.meta or {}).get("question_style")
            styles.add(style)
            prompts.add(a.prompt)
            texts = [o["text"] for o in a.options]
            keys = [o["key"] for o in a.options]
            assert len(texts) >= 2 and len(set(texts)) == len(texts)
            assert a.answer["key"] in keys and len(a.answer["text"]) >= 4
            # 每个干扰项都有错误类型标签，正确项不带标签；标签不出现在学生视图
            allowed_err = {"misconception", "wrong_condition", "concept_confusion", "irrelevant"}
            distractors = [o for o in a.options if o["key"] != a.answer["key"]]
            correct_opt = next(o for o in a.options if o["key"] == a.answer["key"])
            assert distractors and all(o.get("error_type") in allowed_err for o in distractors)
            assert "error_type" not in correct_opt
            assert (a.meta.get("question_design") or {}).get("tagged_distractors") == len(distractors)
            assert all(set(o.keys()) == {"key", "text"} for o in public_question(a)["options"])
            # 旧式「从正确概念表述里选定义」的模板与其它单元定义原句不再作为选项
            assert a.prompt != "下列关于「栈」的描述，哪一项最准确？"
            assert "下列关于「栈」的描述" not in a.prompt
            if style == "misconception_detect":
                # 错误说法是答案，其余是教材中的正确表述
                assert "错误认识" in a.prompt and a.answer["text"].rstrip("。") == "只有递归会用到栈"
            if style == "misconception_correct":
                assert "只有递归会用到栈" in a.prompt
                assert "函数调用、表达式求值" in a.answer["text"]
    assert len(styles) >= 3, styles
    assert {"misconception_detect", "misconception_correct"} & styles
    assert len(prompts) >= 3

    # 查找：条件题（前提变体作为干扰项，答案不被题干预先泄露）
    task, unit = _task_for_unit(db, course, "查找", "understand")
    a = generate_assessment(db, course, task, unit)
    assert (a.meta or {}).get("question_style") == "condition"
    assert "前提" in a.prompt or "条件" in a.prompt
    texts = [o["text"] for o in a.options]
    assert a.answer["text"].startswith("数据必须采用顺序存储结构") and len(texts) == 4
    assert any(("链式存储" in t or "无序" in t or "不必" in t) for t in texts if t != a.answer["text"])
    assert all(t != unit.description for t in texts)


def test_llm_definition_copy_question_is_rejected_and_good_scenario_question_kept(db, samples):
    """LLM 出题：照抄定义/旧背定义句式被拒绝并回退；情境/误区型 4 选项题保留并归一 key。"""
    from edutrace.pipeline import build_course_from_files

    course = build_course_from_files(
        db, 1, "LLM 出题", "系统掌握数据结构", "understand", 240,
        {"focus_topics": ["栈"]}, samples("教材A_数据结构理论.md")
    )
    db.flush()
    task, unit = _task_for_unit(db, course, "栈", "understand")

    class FakeLLM:
        enabled = True

        def __init__(self, payload):
            self.payload = payload
            self.calls = 0

        def chat_json(self, system, user, temperature=0.2):
            self.calls += 1
            assert "禁止" in system and "误区" in user
            return self.payload

    # 1) 旧式「哪项描述最准确」+ 照抄定义 → 拒绝并回退离线
    bad = FakeLLM({
        "question_type": "single_choice",
        "prompt": "下列关于「栈」的描述，哪一项最准确？",
        "options": [
            {"key": "A", "text": unit.description},
            {"key": "B", "text": "栈是先进先出的结构"},
            {"key": "C", "text": "栈只能在两端操作"},
            {"key": "D", "text": "栈不能存储字符"},
        ],
        "answer": {"key": "A"}, "explanation": "",
    })
    a_bad = generate_assessment(db, course, task, unit, llm=bad)
    assert bad.calls == 1 and a_bad.meta.get("mode") == "heuristic"
    assert (a_bad.meta or {}).get("question_style") != "llm_single_choice"
    assert a_bad.quality["passed"] is True

    # 2) 合法情境题（模型给的 key 顺序可被打乱）→ 采用，key 重新映射到 A–D 且 error_type 保留
    good = FakeLLM({
        "question_type": "single_choice",
        "prompt": "某程序需要按“最后进入的先处理”的顺序回退最近的操作记录。下列哪种结构最合适？",
        "options": [
            {"key": "A", "text": "队列：最早进入的元素最先出队", "error_type": "concept_confusion"},
            {"key": "B", "text": "栈：只在一端插入和删除，最后入栈的最先出栈", "error_type": ""},
            {"key": "C", "text": "有序数组：按关键字大小排列", "error_type": "irrelevant"},
            {"key": "D", "text": "哈希表：通过哈希函数直接定位", "error_type": "irrelevant"},
        ],
        "answer": {"key": "B", "text": ""},
        "difficulty": 2,
        "explanation": "回退最近操作符合后进先出，应选栈；队列是先进先出，数组/哈希表不提供该顺序约束。",
    })
    a_good = generate_assessment(db, course, task, unit, llm=good)
    assert a_good.meta.get("mode") == "llm" and a_good.meta.get("question_style") == "llm_single_choice"
    assert a_good.quality["passed"] is True and good.calls == 1
    assert a_good.answer["key"] == "B" and a_good.answer["text"].startswith("栈：只在一端")
    assert {o["key"] for o in a_good.options} == {"A", "B", "C", "D"}
    assert any(o.get("error_type") == "concept_confusion" for o in a_good.options)
    assert all(set(o.keys()) == {"key", "text"} for o in public_question(a_good)["options"])

    # 3) 情境合理但干扰项缺少 error_type 标签 → 拒绝并回退离线题
    no_tag = FakeLLM({
        "question_type": "single_choice",
        "prompt": "某程序需要按“最后进入的先处理”的顺序回退最近的操作记录。下列哪种结构最合适？",
        "options": [
            {"key": "A", "text": "队列：最早进入的元素最先出队"},
            {"key": "B", "text": "栈：只在一端插入和删除，最后入栈的最先出栈"},
            {"key": "C", "text": "有序数组：按关键字大小排列", "error_type": "irrelevant"},
            {"key": "D", "text": "哈希表：通过哈希函数直接定位", "error_type": "irrelevant"},
        ],
        "answer": {"key": "B"}, "difficulty": 2, "explanation": "",
    })
    a_no_tag = generate_assessment(db, course, task, unit, llm=no_tag)
    assert no_tag.calls == 1 and a_no_tag.meta.get("mode") == "heuristic"
    assert a_no_tag.meta.get("question_style") != "llm_single_choice"

    # 4) 干扰项照抄课程内其它知识单元的描述原句 → 拒绝并回退离线题
    other = (
        db.query(KnowledgeUnit)
        .filter(KnowledgeUnit.course_id == course.id, KnowledgeUnit.id != unit.id)
        .order_by(KnowledgeUnit.id)
        .all()
    )
    other_desc = next((u.description for u in other if len(u.description or "") >= 12), "")
    if other_desc:
        copy_desc = FakeLLM({
            "question_type": "single_choice",
            "prompt": "某程序需要按“最后进入的先处理”的顺序回退最近的操作记录。下列哪种结构最合适？",
            "options": [
                {"key": "A", "text": other_desc, "error_type": "concept_confusion"},
                {"key": "B", "text": "栈：只在一端插入和删除，最后入栈的最先出栈"},
                {"key": "C", "text": "有序数组：按关键字大小排列", "error_type": "irrelevant"},
                {"key": "D", "text": "哈希表：通过哈希函数直接定位", "error_type": "irrelevant"},
            ],
            "answer": {"key": "B"}, "difficulty": 2, "explanation": "",
        })
        a_copy = generate_assessment(db, course, task, unit, llm=copy_desc)
        assert copy_desc.calls == 1 and a_copy.meta.get("mode") == "heuristic"
        assert a_copy.meta.get("question_style") != "llm_single_choice"
