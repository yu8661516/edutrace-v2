"""教学引擎测试：调度优先级、动作选择、资源生成、问答检索。"""
from __future__ import annotations

import json
from datetime import timedelta

import pytest

from edutrace.models import CourseTask, KnowledgeUnit, StudentState, TaskDependency, TeachingIntervention, utcnow
from edutrace.pipeline import build_course_from_files
from edutrace.serializers import course_detail
from edutrace.tutoring.classroom import create_question, explain_reading, learning_center, serve_material, serve_reading, submit_answer
from edutrace.tutoring.qa import answer_question, retrieve_chunks
from edutrace.tutoring.scheduler import (
    ACTION_ZH,
    _Context,
    due_reviews,
    next_recommendation,
    weak_points,
)


def _course(db, samples, focus="栈", depth="apply", budget=400, title="教学测试"):
    course = build_course_from_files(
        db, 1, title, "系统掌握数据结构", depth, budget, {"focus_topics": [focus]}, samples()
    )
    db.flush()
    return course


def test_first_recommendation_introduces_root_unit_and_respects_hard_prereqs(db, samples):
    course = _course(db, samples, focus="栈")
    nxt = next_recommendation(db, course)
    assert nxt["action"] == "INTRODUCE"
    assert nxt["task"]["level"] == "understand"
    ctx = _Context(db, course)
    # 任何被推荐/可学的任务，其硬性先修都必须是已完成
    assert ctx.prerequisites_completed(ctx.task_by_id[nxt["task_id"]])
    # 未完成先修的栈应用任务不应排到栈理解之前；且初始阶段依赖未完成
    for t in ctx.tasks:
        for p in ctx.hard_prereqs[t.id]:
            assert ctx.task_by_id[p].status == "not_started"


def test_next_recommendation_skips_conflicted_states_without_planned_task(db, samples):
    """优先级更高但不在当前计划内的冲突/待验证单元应被跳过，继续处理计划内可诊断的任务。"""
    course = _course(db, samples, focus="栈", depth="apply", budget=400, title="冲突调度")
    units = {u.id: u for u in db.query(KnowledgeUnit).filter(KnowledgeUnit.course_id == course.id).all()}
    planned_ids = {t.unit_id for t in db.query(CourseTask).filter(CourseTask.course_id == course.id).all()}
    unplanned = next(u for u in units.values() if u.id not in planned_ids)
    planned = next(u for u in units.values() if u.id in planned_ids)
    now = utcnow()
    db.add_all(
        [
            StudentState(
                user_id=1, course_id=course.id, unit_id=unplanned.id, dimension="understand",
                mastery=0.95, confidence=0.9, evidence_count=3, conflict=True, conflict_direction="high_to_low",
                needs_verification=True, meta={}, updated_at=now,
            ),
            StudentState(
                user_id=1, course_id=course.id, unit_id=planned.id, dimension="understand",
                mastery=0.40, confidence=0.5, evidence_count=1, conflict=True, conflict_direction="high_to_low",
                needs_verification=True, meta={}, updated_at=now,
            ),
        ]
    )
    db.flush()
    nxt = next_recommendation(db, course)
    assert nxt["action"] == "DIAGNOSE"
    assert nxt["task"]["unit_id"] == planned.id
    assert nxt["priority"] is not None


def test_priority_formula_and_weakness_increases_priority(db, samples):
    course = _course(db, samples, focus="栈")
    ctx = _Context(db, course)
    nxt = next_recommendation(db, course)
    task = ctx.task_by_id[nxt["task_id"]]
    unit_title = task.meta.get("unit_title")
    pr = ctx.priority(task)
    comp = pr["components"]
    w = {"goal": 0.25, "weakness": 0.23, "uncertainty": 0.15, "forgetting": 0.15, "impact": 0.12, "cost": 0.10}
    expected = (
        w["goal"] * comp["goal_relevance"] + w["weakness"] * comp["weakness"]
        + w["uncertainty"] * comp["uncertainty"] + w["forgetting"] * comp["forgetting_risk"]
        + w["impact"] * comp["downstream_impact"] - w["cost"] * comp["time_cost"]
    )
    assert abs(pr["score"] - round(expected, 4)) < 1e-3
    assert comp["downstream_impact"] > 0

    # 答错后弱项增加、下一动作转为补救或演示/诊断
    q = create_question(db, course, task.id)
    res = submit_answer(db, course, task.id, q["id"], "Z" if q["question_type"] == "single_choice" else "不知道")
    assert res["evaluation"]["score"] == 0.0
    assert res["task_status"] == "in_progress"
    assert res["next"]["action"] in {"REMEDIATE", "EXPLAIN", "DEMONSTRATE"}
    weak = weak_points(db, course)
    assert weak and any(w["unit_title"] == unit_title for w in weak)
    target_weak = next(w for w in weak if w["unit_title"] == unit_title)
    assert any("掌握度" in r for r in target_weak["reasons"])
    # 已更新任务状态
    assert db.get(CourseTask, task.id).status in {"in_progress", "completed"}
    lc = learning_center(db, course)
    assert lc["progress"]["weak_count"] >= 1 and lc["progress"]["in_progress_tasks"] >= 1
    assert lc["next"]["action"] in ACTION_ZH


def test_material_generation_actions_cache_and_citations(db, samples):
    course = _course(db, samples, focus="栈")
    nxt = next_recommendation(db, course)
    task_id = nxt["task_id"]
    m1 = serve_material(db, course, task_id)
    assert m1["action"] == "INTRODUCE"
    assert m1["citations"] and all(c["document_title"] and c["quote"] for c in m1["citations"])
    unit_title = m1["unit"]["title"]
    assert unit_title in m1["explanation"] and m1["key_points"] and m1["example"]
    assert m1["task"]["level"] == "understand"
    m2 = serve_material(db, course, task_id)
    assert m2["generated_by"] == "cache"  # 同状态同动作命中缓存
    m3 = serve_material(db, course, task_id, action="EXPLAIN")
    assert m3["action"] == "EXPLAIN" and m3["action_zh"] == "系统讲解"
    assert m3["generated_by"] == "heuristic"
    evs = db.query(TeachingIntervention).filter_by(course_id=course.id).all()
    assert len(evs) == 2  # 缓存命中不重复记录干预
    assert all(e.action in ACTION_ZH for e in evs)
    # 任务进入进行中
    assert db.get(CourseTask, task_id).status == "in_progress"


def test_material_structured_sections_and_substantive_concept_explanation(db, samples):
    """学习材料应结构清晰、区分度明确，概念精讲具备可学习的实质内容。"""
    course = _course(db, samples, focus="栈")
    task_id = next_recommendation(db, course)["task_id"]
    mat = serve_material(db, course, task_id)
    assert mat["material_version"] == "v2" and mat.get("material_revision") == "v2.2"
    # 概念精讲应是连贯行文：无「下面从…展开」「这些概念从不同侧面」「教材首先给出了 N 个」等模板套话与重复标点
    joined = "\n".join(mat["concept_paragraphs"])
    for bad in ("下面从", "从不同侧面", "教材首先给出了", "掌握这些内容不仅要", "理解是否到位", "。；", "；。", "。。"):
        assert bad not in joined, (bad, joined)
    assert mat["definition"] and mat["concept_paragraphs"] and len(mat["concept_paragraphs"]) >= 3
    # 概念精讲不能是寥寥数语：应包含定义 + 关键概念 + 方法/示例/目标等完整段落
    assert len(mat["explanation"]) >= 260, len(mat["explanation"])
    assert "概念定义" in [s["title"] for s in mat["sections"]]
    assert {"definition", "concept", "points", "example", "check"} <= {s["id"] for s in mat["sections"]}
    concept = next(s for s in mat["sections"] if s["id"] == "concept")
    assert all(isinstance(p, str) and len(p) >= 12 for p in concept["paragraphs"])
    points = next(s for s in mat["sections"] if s["id"] == "points")
    assert points["items"] and all(it.get("title") and it.get("text") for it in points["items"])
    # 栈单元包含「常见误区」细节实体 -> 单独成节
    assert "pitfalls" in {s["id"] for s in mat["sections"]}
    pitfalls = next(s for s in mat["sections"] if s["id"] == "pitfalls")
    assert pitfalls["items"] and all(it.get("text") for it in pitfalls["items"])
    # 学情/动作提示与讲解分离
    assert mat["action_note"] and "掌握度" in mat["action_note"]
    assert "掌握度约" not in mat["explanation"]
    assert mat["key_points"] and mat["example"] and mat["check_question"] and mat["citations"]


def _task_for_unit(db, course, title):
    rows = db.query(CourseTask).filter(CourseTask.course_id == course.id).all()
    for t in rows:
        u = db.get(KnowledgeUnit, t.unit_id)
        if u is not None and u.title == title:
            return t
    raise AssertionError(f"task for unit {title} not found")


def test_reading_view_exposes_original_text_and_offline_explain_fallback(db, samples):
    """V2.3 原文优先：默认返回教材原文段落；按需精讲在无 LLM 时诚实回退离线导读。"""
    course = _course(db, samples, focus="栈", depth="understand", budget=300)
    task_id = _task_for_unit(db, course, "栈").id
    reading = serve_reading(db, course, task_id)
    assert reading["meta"]["has_original"] is True and reading["meta"]["source_count"] >= 2
    src = reading["sources"][0]
    assert src["document_title"] and src["section"] and src["page"] >= 1 and src.get("fallback") is False
    joined = "\n".join(src["paragraphs"])
    assert "栈" in joined and "后进先出" in joined and len(src["paragraphs"]) >= 3
    assert "后进先出" in reading["terms"] and "栈溢出" in reading["terms"] and "Stack" in reading["terms"]
    sup = reading["supplements"]
    assert sup["key_point_items"] and sup["example"] and sup["check_question"] and sup["misconceptions"]
    assert reading["task"]["id"] == task_id and reading["action"] in ACTION_ZH
    # 阅读原文即视为开始学习（not_started -> in_progress），但不产生掌握度证据
    assert db.get(CourseTask, task_id).status == "in_progress"
    assert db.query(StudentState).filter_by(course_id=course.id, unit_id=reading["unit"]["id"]).count() == 0

    # 离线按需精讲（整节中的第 1 段）
    res = explain_reading(db, course, task_id, mode="simple", paragraph_index=0)
    assert res["explained_by"] == "offline_guide" and res["cached"] is False
    assert res["target"]["paragraph_index"] == 0 and res["target"]["label"] == "第 1 段"
    assert len(res["explanation"]) >= 80 and res["takeaway"] and res["citations"]
    assert "离线" in res["note"] and "未启用" in res["note"]

    # 四种模式 + 选中原文片段 + 整节
    for mode in ("simple", "example", "prereq", "contrast"):
        r = explain_reading(db, course, task_id, mode=mode, selection="后进先出是栈最本质的约束")
        assert r["explained_by"] == "offline_guide" and r["target"]["is_selection"] is True
        assert len(r["explanation"]) >= 40 and r["takeaway"] and r["mode_zh"]
    whole = explain_reading(db, course, task_id, mode="example")
    assert whole["target"]["label"] == "本节原文" and "例子" in (whole["explanation"] + whole["takeaway"])
    whole_prereq = explain_reading(db, course, task_id, mode="prereq")
    assert "线性表" in whole_prereq["explanation"]

    # 非法参数
    with pytest.raises(ValueError):
        explain_reading(db, course, task_id, mode="bad-mode")
    with pytest.raises(ValueError):
        explain_reading(db, course, task_id, paragraph_index=999)
    with pytest.raises(ValueError):
        explain_reading(db, course, task_id, chunk_id=999999)

    # 按需精讲记录教学干预（on_demand_explain），不产生学习事件/掌握度证据
    exps = [e for e in db.query(TeachingIntervention).filter_by(course_id=course.id, action="EXPLAIN").all()
            if (e.meta or {}).get("kind") == "on_demand_explain"]
    assert len(exps) >= 5 and all((e.meta or {}).get("explained_by") == "offline_guide" for e in exps)
    assert db.query(StudentState).filter_by(course_id=course.id).count() == 0


def test_on_demand_explain_llm_quality_cache_and_fallback(db, samples):
    """V2.3 按需精讲：LLM 成功时标注 AI 生成并缓存；输出过短/失败时回退离线导读。"""

    class FakeLLM:
        enabled = True

        def __init__(self, explanation="这段原文在讲栈的后进先出特性。\n\n可以把它想成一摞盘子：最后放上去的盘子最先被拿走，这就是原文说的 LIFO。",
                         takeaway="栈是后进先出"):
            self.calls = 0
            self.explanation = explanation
            self.takeaway = takeaway

        def chat_json(self, system, user, temperature=0.2):
            self.calls += 1
            assert "【精讲模式】" in user and "后进先出" in user
            return {"explanation": self.explanation, "takeaway": self.takeaway}

    course = _course(db, samples, focus="栈", depth="understand", budget=300)
    task_id = _task_for_unit(db, course, "栈").id
    fake = FakeLLM()
    r1 = explain_reading(db, course, task_id, mode="simple", paragraph_index=1, llm=fake)
    assert r1["explained_by"] == "llm" and r1["cached"] is False and fake.calls == 1
    assert "AI 生成" in r1["note"] and "LIFO" in r1["explanation"] and r1["takeaway"] == "栈是后进先出"
    # 相同（模式, 段落）命中缓存，不重复调用
    r2 = explain_reading(db, course, task_id, mode="simple", paragraph_index=1, llm=fake)
    assert r2["cached"] is True and fake.calls == 1 and r2["explanation"] == r1["explanation"]
    # 换模式需重新生成
    r3 = explain_reading(db, course, task_id, mode="contrast", paragraph_index=1, llm=fake)
    assert r3["explained_by"] == "llm" and r3["cached"] is False and fake.calls == 2 and r3["mode_zh"] == "对比易混"
    # 输出过短（寥寥数语）→ 自动回退离线导读
    bad = FakeLLM(explanation="栈就是后进先出。", takeaway="")
    r4 = explain_reading(db, course, task_id, mode="example", paragraph_index=2, llm=bad)
    assert r4["explained_by"] == "offline_guide" and "离线" in r4["note"] and len(r4["explanation"]) >= 40


def test_answer_correct_completes_task_and_mastery_rises(db, samples):
    course = _course(db, samples, focus="栈")
    nxt = next_recommendation(db, course)
    task_id = nxt["task_id"]
    q = create_question(db, course, task_id)
    task = db.get(CourseTask, task_id)
    unit = db.get(KnowledgeUnit, task.unit_id)
    # 根据题型构造正确答案
    correct = {
        "single_choice": q["answer"]["key"] if "answer" in q else None,
        "fill_blank": unit.title,
        "short_answer": f"{unit.title}：{unit.description} 例如应用场景与步骤：先分析条件，再用于具体问题。",
        "numeric": str(q.get("answer", {}).get("value", "")),
    }.get(q["question_type"], unit.title)
    if correct is None:
        # 公开题视图不含答案，直接查询评估记录中的答案
        from edutrace.models import Assessment

        a = db.get(Assessment, q["id"])
        correct = a.answer.get("key") or (a.answer.get("accepted") or [unit.title])[0] or str(a.answer.get("value"))
    res = submit_answer(db, course, task_id, q["id"], correct)
    assert res["evaluation"]["score"] >= 0.7 or q["question_type"] == "short_answer"
    if res["evaluation"]["score"] >= 0.70 and not res["evaluation"]["requires_review"]:
        assert res["task_completed_now"] is True
        assert db.get(CourseTask, task_id).status == "completed"
    mu = res["memory_updates"][0]
    assert mu["state"]["evidence_count"] >= 1
    assert mu["claim"]["version"] >= 1
    assert mu["after"]["mastery"] > 0.3
    # 提交答案事件是单一事实源
    from edutrace.models import LearningEvent

    assert db.query(LearningEvent).filter_by(course_id=course.id, event_type="answer_submitted").count() == 1


def test_review_recommendation_when_mastered_state_is_decayed(db, samples):
    course = _course(db, samples, focus="栈")
    nxt = next_recommendation(db, course)
    task = db.get(CourseTask, nxt["task_id"])
    # 模拟 25 天前已掌握
    past = utcnow() - timedelta(days=25)
    from edutrace.memory.engine import record_evidence
    from edutrace.memory.event_store import append_event

    for level_task in db.query(CourseTask).filter_by(course_id=course.id, unit_id=task.unit_id).all():
        ev = append_event(db, 1, course.id, "answer_submitted", {"score": 0.98}, task_id=level_task.id, unit_id=task.unit_id, created_at=past)
        record_evidence(db, 1, course.id, {
            "unit_id": task.unit_id, "dimension": level_task.level, "score": 0.98,
            "evidence_strength": 0.95, "grading_confidence": 0.95, "result": "correct",
        }, event=ev, now=past)
        level_task.status = "completed"
    db.flush()
    due = due_reviews(db, course)
    assert due, "衰减后的已掌握状态应产生复习风险"
    unit_title = task.meta.get("unit_title")
    assert due[0]["unit_title"] == unit_title
    nxt2 = next_recommendation(db, course)
    assert nxt2["action"] == "REVIEW"
    assert nxt2["is_review"] is True
    assert "复习" in nxt2["rationale"]
    mat = serve_material(db, course, nxt2["task_id"])
    assert mat["action"] == "REVIEW"


def test_all_tasks_completed_gives_complete(db, samples):
    course = _course(db, samples, focus="栈")
    for t in db.query(CourseTask).filter_by(course_id=course.id).all():
        t.status = "completed"
    db.flush()
    nxt = next_recommendation(db, course)
    assert nxt["action"] == "COMPLETE"
    assert nxt["all_completed"] is True


def test_qa_hybrid_retrieval_returns_grounded_answer_and_memory_note(db, samples):
    course = _course(db, samples, focus="哈希表")
    chunks = retrieve_chunks(db, course.id, "哈希表如何解决冲突？", top_k=4)
    assert chunks and chunks[0]["text"]
    # 检索结果按分数降序
    assert all(chunks[i]["score"] >= chunks[i + 1]["score"] for i in range(len(chunks) - 1))
    result = answer_question(db, course, "哈希表如何解决冲突？")
    assert result["mode"] == "extractive"
    assert result["citations"] and "[资料1]" in result["answer"]
    assert result["citations"][0]["document_title"]
    # 未知问题：仍给出资料中检索到的内容或明确说明，不编造文献引用
    result2 = answer_question(db, course, "量子力学的薛定谔方程是什么？")
    assert result2["citations"] is not None
    assert result2["answer"]
    # 问答被记录为学习事件
    from edutrace.models import LearningEvent

    assert db.query(LearningEvent).filter_by(course_id=course.id, event_type="question_asked").count() == 2


def _correct_answer_text(db, task, q, unit):
    from edutrace.models import Assessment

    a = db.get(Assessment, q["id"])
    if a.question_type == "single_choice":
        return a.answer["key"]
    if a.question_type == "fill_blank":
        return (a.answer.get("accepted") or [unit.title])[0]
    return f"{unit.title}：{unit.description} 例如应用场景与步骤：先分析条件，再用于具体问题。"


def test_passed_but_low_mastery_triggers_consolidation_before_new_tasks(db, samples):
    """已通过但掌握度低于巩固阈值：应先巩固该任务，而不是直接推进到依赖它的后续内容。"""
    from edutrace.config import CONSOLIDATION_THRESHOLD

    course = _course(db, samples, focus="栈", depth="apply", budget=400, title="巩固测试")
    nxt = next_recommendation(db, course)
    task_id = nxt["task_id"]
    task = db.get(CourseTask, task_id)
    unit = db.get(KnowledgeUnit, task.unit_id)
    # 第一次答错（低掌握），第二次答对（通过任务）；单次答对按设计不触发低→高冲突
    q1 = create_question(db, course, task_id)
    wrong = "Z" if q1["question_type"] == "single_choice" else "完全错误的答案"
    submit_answer(db, course, task_id, q1["id"], wrong)
    q2 = create_question(db, course, task_id)
    res = submit_answer(db, course, task_id, q2["id"], _correct_answer_text(db, task, q2, unit))
    assert res["task_status"] == "completed" and res["task_completed_now"] is True
    mu = res["memory_updates"][0]
    assert mu["after"]["mastery"] < CONSOLIDATION_THRESHOLD, "该场景应产生“已通过但未达巩固阈值”的状态"
    # 下一步：仍然推荐同一任务进行巩固，而不是直接跳到新任务
    nxt2 = next_recommendation(db, course)
    assert nxt2["task_id"] == task_id
    assert nxt2["consolidation"] is True
    assert nxt2["action"] in {"REMEDIATE", "EXPLAIN", "DEMONSTRATE", "PRACTICE", "ASSESS"}
    assert "巩固" in nxt2["rationale"] and "未达到" in nxt2["rationale"]
    assert nxt2["mastery_stage"] == "passed_low"
    # 继续答对直至掌握度达到巩固阈值后，不再建议巩固该任务
    for _ in range(3):
        qn = create_question(db, course, task_id)
        rn = submit_answer(db, course, task_id, qn["id"], _correct_answer_text(db, task, qn, unit))
        if rn["memory_updates"][0]["after"]["mastery"] >= CONSOLIDATION_THRESHOLD:
            break
    nxt3 = next_recommendation(db, course)
    assert not (nxt3.get("consolidation") and nxt3.get("task_id") == task_id)


def test_learning_stage_semantics_distinguish_learned_passed_mastered():
    from edutrace.memory.status import is_mastered_state, learning_stage, needs_consolidation

    mastered = {"mastery_at_update": 0.86, "confidence": 0.70, "evidence_count": 3, "conflict": False, "needs_verification": False}
    passed = {"mastery_at_update": 0.55, "confidence": 0.50, "evidence_count": 1}
    passed_low = {"mastery_at_update": 0.30, "confidence": 0.35, "evidence_count": 2}
    assert learning_stage("not_started", None) == "not_started"
    assert learning_stage("in_progress", {"mastery": 0.3, "evidence_count": 1}) == "learning"
    assert learning_stage("completed", passed) == "passed"
    assert learning_stage("completed", passed_low) == "passed_low"
    assert learning_stage("completed", mastered) == "mastered"
    assert learning_stage("completed", {**mastered, "conflict": True}) == "needs_diagnosis"
    assert is_mastered_state(mastered) is True
    assert is_mastered_state({**mastered, "evidence_count": 1}) is False
    assert is_mastered_state({**mastered, "confidence": 0.5}) is False
    assert needs_consolidation("completed", passed_low) is True
    assert needs_consolidation("completed", passed) is False


def test_multihop_diagnosis_ranks_prerequisite_gaps(db, samples):
    """多跳根因诊断：找到目标单元的先修链，识别薄弱/未学习的先修单元并给出可执行计划。"""
    from edutrace.models import StudentState
    from edutrace.tutoring.diagnosis import diagnose_task

    course = _course(db, samples, focus="哈希表", depth="apply", budget=600, title="根因诊断测试")
    tasks = db.query(CourseTask).filter_by(course_id=course.id).all()
    units = {u.id: u for u in db.query(KnowledgeUnit).filter_by(course_id=course.id).all()}
    target = next(t for t in tasks if units[t.unit_id].title == "哈希表" and t.level == "apply")
    now = utcnow()
    assert units[target.unit_id].prerequisite_unit_ids, "目标单元应有先修依赖"

    d0 = diagnose_task(db, course, target, now=now)
    assert d0["ancestors_checked"] and d0["root_causes"] and d0["primary_hypothesis"] is not None
    titles = [rc["unit_title"] for rc in d0["root_causes"]]
    assert "查找" in titles
    assert all("missing_evidence" in rc["signals"] for rc in d0["root_causes"])
    assert d0["used_llm"] is False and d0["plan"]

    # 构造学情：查找薄弱，其余先修均已掌握
    lookup_unit = next(u for u in units.values() if u.title == "查找")
    for anc in d0["ancestors_checked"]:
        ut = units[anc["unit_id"]]
        weak = ut.id == lookup_unit.id
        db.add(
            StudentState(
                user_id=1, course_id=course.id, unit_id=ut.id, dimension="apply",
                mastery=0.20 if weak else 0.88, confidence=0.30 if weak else 0.80,
                evidence_count=1 if weak else 3, conflict=False, needs_verification=False,
                review_count=0, meta={}, updated_at=now,
            )
        )
    db.flush()
    d1 = diagnose_task(db, course, target, now=now)
    primary = d1["primary_hypothesis"]
    assert primary is not None and primary["unit_title"] == "查找"
    assert "low_mastery" in primary["signals"] and primary["hop"] == 1
    assert primary["path"] == ["哈希表", "查找"]
    assert primary["suggested_task_id"] is not None
    assert any("查找" in step for step in d1["plan"])
    assert any("查找" in rc["unit_title"] for rc in d1["root_causes"])
    assert len(d1["root_causes"]) == 1

    # 补齐查找后：先修链无缺口，诊断转为“当前单元内部原因”
    st = db.query(StudentState).filter_by(course_id=course.id, unit_id=lookup_unit.id, dimension="apply").first()
    st.mastery = 0.88
    st.confidence = 0.80
    st.evidence_count = 3
    st.updated_at = now
    db.flush()
    d2 = diagnose_task(db, course, target, now=now)
    assert d2["primary_hypothesis"] is None and d2["root_causes"] == []
    assert "未发现明显先修缺口" in d2["summary"]
