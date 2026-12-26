"""长期记忆引擎测试：证据更新、声明生命周期、冲突、遗忘、修正与迁移。"""
from __future__ import annotations

from datetime import timedelta

import pytest

from edutrace.memory.engine import (
    correct_state,
    forget_state,
    get_states_view,
    record_evidence,
    view_state,
)
from edutrace.memory.event_store import append_event
from edutrace.memory.forgetting import decayed_mastery, forgetting_risk, half_life_days
from edutrace.memory.knowledge_tracing import bkt_update, likelihood_ratio
from edutrace.models import Course, KnowledgeUnit, LearningEvent, MemoryClaim, StudentState, utcnow
from edutrace.pipeline import build_course_from_files


def _ev(unit_id, score, dimension="understand", strength=0.95, gc=0.95, result=None):
    return {
        "unit_id": unit_id, "dimension": dimension, "score": score,
        "evidence_strength": strength, "grading_confidence": gc,
        "result": result or ("correct" if score >= 0.75 else "partial" if score >= 0.35 else "incorrect"),
    }


def _new_course(db, title="记忆测试", focus="栈", depth="apply", budget=300, samples=None):
    course = build_course_from_files(
        db, 1, title, "系统掌握数据结构", depth, budget, {"focus_topics": [focus]}, samples()
    )
    db.flush()
    return course


def test_bkt_monotonic_and_reliability_controls_update():
    base = 0.3
    up = bkt_update(base, 1.0, 0.9)
    down = bkt_update(base, 0.0, 0.9)
    assert up > base > down
    # 低可靠性证据影响更小
    assert abs(bkt_update(base, 1.0, 0.2) - base) < abs(up - base)
    assert likelihood_ratio(1.0) > 1 > likelihood_ratio(0.0)


def test_evidence_updates_state_and_claim_versions(db, samples):
    course = _new_course(db, samples=samples)
    unit = db.query(KnowledgeUnit).filter_by(course_id=course.id, title="栈").first()
    now = utcnow()
    t1 = now - timedelta(days=2)
    ev = append_event(db, 1, course.id, "answer_submitted", {"score": 0.95}, unit_id=unit.id, created_at=t1)
    r1 = record_evidence(db, 1, course.id, _ev(unit.id, 0.95), event=ev, now=t1)
    st1, c1 = r1["state"], r1["claim"]
    assert r1["change_kind"] == "updated"
    assert c1.version == 1 and c1.status == "active" and (st1.meta or {}).get("evidence_event_ids")
    assert ev.id in c1.evidence_event_ids
    assert st1.mastery > 0.3 and st1.confidence > 0

    ev2 = append_event(db, 1, course.id, "answer_submitted", {"score": 0.92}, unit_id=unit.id, created_at=now)
    r2 = record_evidence(db, 1, course.id, _ev(unit.id, 0.92), event=ev2, now=now)
    assert r2["claim"].version == 2
    assert r2["state"].mastery > st1.mastery or r2["state"].mastery > 0.7
    claims = db.query(MemoryClaim).filter_by(course_id=course.id, unit_id=unit.id, dimension="understand").order_by(MemoryClaim.version).all()
    assert [c.version for c in claims] == [1, 2]
    assert claims[0].status == "superseded" and claims[1].status == "active"
    # 间隔 2 天的达标作答计为 1 次有效复习
    assert r2["state"].review_count == 1

    # 低可靠性误触（证据薄弱）不触发冲突
    ev3 = append_event(db, 1, course.id, "answer_submitted", {}, unit_id=unit.id, created_at=now + timedelta(minutes=5))
    r3 = record_evidence(db, 1, course.id, _ev(unit.id, 0.0, strength=0.1, gc=0.5), event=ev3, now=now + timedelta(minutes=5))
    assert r3["conflict_opened"] is False
    assert r3["state"].conflict is False

    # 所有状态变更均有事件记录（单一事实源）
    events = db.query(LearningEvent).filter_by(course_id=course.id).all()
    assert any(e.event_type == "memory_updated" for e in events)


def test_review_count_only_for_spaced_successful_reviews(db, samples):
    """同一天反复作答或答错不计为有效复习；只有间隔足够且达标的作答才延长半衰期。"""
    course = _new_course(db, samples=samples)
    unit = db.query(KnowledgeUnit).filter_by(course_id=course.id, title="栈").first()
    t0 = utcnow() - timedelta(days=4)
    ev = append_event(db, 1, course.id, "answer_submitted", {}, unit_id=unit.id, created_at=t0)
    r1 = record_evidence(db, 1, course.id, _ev(unit.id, 0.95), event=ev, now=t0)
    assert r1["state"].review_count == 0  # 首次证据不算复习

    # 同一天连续两次答对：不增加复习次数
    t0b = t0 + timedelta(minutes=10)
    ev2 = append_event(db, 1, course.id, "answer_submitted", {}, unit_id=unit.id, created_at=t0b)
    r2 = record_evidence(db, 1, course.id, _ev(unit.id, 1.0), event=ev2, now=t0b)
    assert r2["state"].review_count == 0

    # 间隔 2 天后答错：不计为有效复习
    t1 = t0 + timedelta(days=2)
    ev3 = append_event(db, 1, course.id, "answer_submitted", {}, unit_id=unit.id, created_at=t1)
    r3 = record_evidence(db, 1, course.id, _ev(unit.id, 0.0), event=ev3, now=t1)
    assert r3["state"].review_count == 0

    # 再间隔 2 天后答对：计为 1 次有效复习
    t2 = t1 + timedelta(days=2)
    ev4 = append_event(db, 1, course.id, "answer_submitted", {}, unit_id=unit.id, created_at=t2)
    r4 = record_evidence(db, 1, course.id, _ev(unit.id, 0.95), event=ev4, now=t2)
    assert r4["state"].review_count == 1


def test_low_to_high_conflict_requires_at_least_two_prior_evidences(db, samples):
    """新手首次答错后再答对属于正常学习进步，不应触发低→高冲突；已有 2 条证据后才可触发。"""
    course = _new_course(db, samples=samples)
    unit = db.query(KnowledgeUnit).filter_by(course_id=course.id, title="栈").first()
    t0 = utcnow() - timedelta(days=3)
    ev = append_event(db, 1, course.id, "answer_submitted", {}, unit_id=unit.id, created_at=t0)
    r1 = record_evidence(db, 1, course.id, _ev(unit.id, 0.0), event=ev, now=t0)
    assert r1["change_kind"] == "updated" and r1["state"].mastery < 0.38

    t1 = t0 + timedelta(days=1)
    ev2 = append_event(db, 1, course.id, "answer_submitted", {}, unit_id=unit.id, created_at=t1)
    r2 = record_evidence(db, 1, course.id, _ev(unit.id, 1.0), event=ev2, now=t1)
    # 只有 1 条先前证据：视为正常学习进步，不打开冲突
    assert r2["change_kind"] == "updated" and r2["conflict_opened"] is False
    assert r2["state"].conflict is False

    t2 = t1 + timedelta(days=1)
    ev3 = append_event(db, 1, course.id, "answer_submitted", {}, unit_id=unit.id, created_at=t2)
    r3 = record_evidence(db, 1, course.id, _ev(unit.id, 1.0), event=ev3, now=t2)
    # 已有 2 条证据且掌握度仍低，再次高可信答对才可能触发低→高冲突
    assert r3["change_kind"] == "conflict_opened" and r3["state"].conflict_direction == "low_to_high"


def test_conflict_opened_and_resolved_confirming_new_state(db, samples):
    course = _new_course(db, samples=samples)
    unit = db.query(KnowledgeUnit).filter_by(course_id=course.id, title="栈").first()
    now = utcnow()
    ev = append_event(db, 1, course.id, "answer_submitted", {}, unit_id=unit.id, created_at=now - timedelta(days=2))
    record_evidence(db, 1, course.id, _ev(unit.id, 0.96), event=ev, now=now - timedelta(days=2))
    ev2 = append_event(db, 1, course.id, "answer_submitted", {}, unit_id=unit.id, created_at=now - timedelta(hours=2))
    r = record_evidence(db, 1, course.id, _ev(unit.id, 0.0), event=ev2, now=now - timedelta(hours=2))
    assert r["conflict_opened"] is True
    st = r["state"]
    assert st.conflict is True and st.conflict_direction == "high_to_low"
    assert r["claim"].status == "disputed"
    assert r["claim"].meta.get("previous_claim")
    # 冲突期间旧 active 声明仍保留（未被立即推翻），并 append 了 memory_conflict 事件
    assert db.query(LearningEvent).filter_by(course_id=course.id, event_type="memory_conflict").count() == 1
    mastery_before = st.mastery

    # 第二次同类失败 -> 确认新状态（低掌握），disputed 变为 superseded
    ev3 = append_event(db, 1, course.id, "answer_submitted", {}, unit_id=unit.id, created_at=now - timedelta(minutes=30))
    r2 = record_evidence(db, 1, course.id, _ev(unit.id, 0.0), event=ev3, now=now - timedelta(minutes=30))
    assert r2["change_kind"] == "conflict_confirmed"
    assert r2["state"].conflict is False and r2["state"].needs_verification is False
    assert r2["state"].mastery < mastery_before
    assert db.query(MemoryClaim).filter_by(course_id=course.id, unit_id=unit.id, dimension="understand", status="disputed").count() == 0
    assert db.query(LearningEvent).filter_by(course_id=course.id, event_type="memory_conflict_resolved").count() == 1


def test_conflict_resolved_as_false_alarm_when_old_state_reconfirmed(db, samples):
    course = _new_course(db, samples=samples)
    unit = db.query(KnowledgeUnit).filter_by(course_id=course.id, title="栈").first()
    now = utcnow()
    t0 = now - timedelta(days=3)
    ev = append_event(db, 1, course.id, "answer_submitted", {}, unit_id=unit.id, created_at=t0)
    record_evidence(db, 1, course.id, _ev(unit.id, 0.98), event=ev, now=t0)
    ev2 = append_event(db, 1, course.id, "answer_submitted", {}, unit_id=unit.id, created_at=t0 + timedelta(hours=5))
    opened = record_evidence(db, 1, course.id, _ev(unit.id, 0.0), event=ev2, now=t0 + timedelta(hours=5))
    assert opened["change_kind"] == "conflict_opened"
    opened_mastery = opened["state"].mastery
    # 再次答对 -> 判定为一次失误（false alarm），冲突关闭
    ev3 = append_event(db, 1, course.id, "answer_submitted", {}, unit_id=unit.id, created_at=t0 + timedelta(hours=8))
    resolved = record_evidence(db, 1, course.id, _ev(unit.id, 1.0), event=ev3, now=t0 + timedelta(hours=8))
    assert resolved["change_kind"] == "conflict_false_alarm"
    assert resolved["state"].conflict is False
    assert resolved["state"].mastery > opened_mastery
    claims = db.query(MemoryClaim).filter_by(course_id=course.id, unit_id=unit.id, dimension="understand", status="active").all()
    assert len(claims) == 1
    assert db.query(MemoryClaim).filter(MemoryClaim.course_id == course.id, MemoryClaim.status == "disputed").count() == 0


def test_forgetting_decay_and_review_risk():
    hl = half_life_days(0.8, 0)
    assert 10 < hl < 15
    assert half_life_days(0.8, 4) > hl
    assert decayed_mastery(0.8, 0) == pytest.approx(0.8)
    d1 = decayed_mastery(0.8, 10, 0)
    d2 = decayed_mastery(0.8, 30, 0)
    assert 0.05 <= d2 < d1 < 0.8
    # 半衰期正好衰减一半（扣除基线）
    assert decayed_mastery(0.8, hl, 0) == pytest.approx(0.05 + (0.8 - 0.05) * 0.5, rel=1e-6)
    r = forgetting_risk(0.8, 20, 0)
    assert 0.3 < r < 0.8
    assert forgetting_risk(0.8, 0) == 0.0
    assert forgetting_risk(0.04, 100) == 0.0
    assert forgetting_risk(0.8, 20, 4) < r  # 复习次数越多遗忘风险越低


def test_view_state_applies_decay_without_mutating(db, samples):
    course = _new_course(db, samples=samples)
    unit = db.query(KnowledgeUnit).filter_by(course_id=course.id, title="栈").first()
    now = utcnow()
    past = now - timedelta(days=20)
    ev = append_event(db, 1, course.id, "answer_submitted", {}, unit_id=unit.id, created_at=past)
    r = record_evidence(db, 1, course.id, _ev(unit.id, 0.98), event=ev, now=past)
    st = r["state"]
    stored = st.mastery
    v = view_state(st, now)
    assert st.mastery == stored  # 读取视图不修改存储值
    assert v["mastery"] < stored and v["days_since_update"] == pytest.approx(20, abs=0.01)
    assert v["forgetting_risk"] > 0
    assert v["mastery_at_update"] == pytest.approx(stored, abs=1e-4)


def test_manual_correction_and_forgetting(db, samples):
    course = _new_course(db, samples=samples)
    unit = db.query(KnowledgeUnit).filter_by(course_id=course.id, title="栈").first()
    res = correct_state(db, 1, course.id, unit.id, "understand", 0.9, "人工复核")
    assert res["state"].mastery == pytest.approx(0.9)
    assert res["claim"].status == "active" and res["claim"].meta.get("kind") == "manual_correction"
    assert res["claim"].version == 1
    assert res["event"].event_type == "memory_corrected"
    # 再次修正 -> 新版本声明，旧声明 superseded
    res2 = correct_state(db, 1, course.id, unit.id, "understand", 0.4, "再次修正")
    assert res2["claim"].version == 2
    assert db.query(MemoryClaim).filter_by(course_id=course.id, unit_id=unit.id, dimension="understand", status="superseded").count() == 1
    # 遗忘：删除状态，声明标记 forgotten，但保留审计事件
    fr = forget_state(db, 1, course.id, unit.id, "understand")
    assert fr["removed"] and fr["removed"][0]["mastery"] == pytest.approx(0.4)
    assert db.query(StudentState).filter_by(course_id=course.id, unit_id=unit.id, dimension="understand").count() == 0
    statuses = {c.status for c in db.query(MemoryClaim).filter_by(course_id=course.id, unit_id=unit.id, dimension="understand").all()}
    assert "forgotten" in statuses
    assert db.query(LearningEvent).filter_by(course_id=course.id, event_type="memory_forgotten").count() == 1


def test_cross_course_migration_same_depth_inherits_and_different_depth_requires_diagnosis(db, samples):
    src = _new_course(db, title="先修课", focus="栈", depth="apply", samples=samples)
    unit = db.query(KnowledgeUnit).filter_by(course_id=src.id, title="栈").first()
    now = utcnow()
    ev = append_event(db, 1, src.id, "answer_submitted", {}, unit_id=unit.id, created_at=now - timedelta(days=3))
    record_evidence(db, 1, src.id, _ev(unit.id, 0.95, dimension="apply"), event=ev, now=now - timedelta(days=3))
    db.query(Course).filter_by(id=src.id).update({Course.status: "ready"})
    src.status = "ready"

    # 同深度新课：精确同名单元 -> 继承状态（概率衰减但置信度略降）
    same = _new_course(db, title="同深度新课", focus="栈", depth="apply", samples=samples)
    mig = (same.meta or {}).get("migration")
    assert mig and mig["inherited"], "同深度同名单元应继承记忆"
    inherited_titles = {x["title"] for x in mig["inherited"]}
    assert "栈" in inherited_titles
    new_unit = db.query(KnowledgeUnit).filter_by(course_id=same.id, title="栈").first()
    st = db.query(StudentState).filter_by(course_id=same.id, unit_id=new_unit.id, dimension="apply").first()
    assert st is not None and st.mastery > 0.4 and st.meta.get("migrated_from", {}).get("course_id") == src.id
    assert db.query(MemoryClaim).filter_by(course_id=same.id, unit_id=new_unit.id, dimension="apply", status="active").count() == 1

    # 不同深度新课：仅作为参考并标记待验证，不直接确信
    diff = _new_course(db, title="分析深度新课", focus="栈", depth="analyze", samples=samples)
    mig2 = (diff.meta or {}).get("migration")
    assert mig2 and mig2["diagnostic_required"], "不同深度应有待诊断参考记忆"
    diag_titles = {x["title"] for x in mig2["diagnostic_required"]}
    assert "栈" in diag_titles
    new_unit2 = db.query(KnowledgeUnit).filter_by(course_id=diff.id, title="栈").first()
    st2 = db.query(StudentState).filter_by(course_id=diff.id, unit_id=new_unit2.id, dimension="apply").first()
    assert st2 is not None and st2.needs_verification is True and st2.confidence <= 0.25
    assert st2.evidence_count == 0


def test_correction_source_changes_confidence_policy(db, samples):
    """教师审核修正置信度 0.98；学生自述修正置信度较低（0.72），并记录来源。"""
    course = _new_course(db, samples=samples)
    unit = db.query(KnowledgeUnit).filter_by(course_id=course.id, title="栈").first()
    r_teacher = correct_state(db, 1, course.id, unit.id, "understand", 0.8, "教师复核", source="teacher")
    assert r_teacher["state"].confidence == pytest.approx(0.98)
    assert r_teacher["claim"].meta.get("source") == "teacher"
    r_student = correct_state(db, 1, course.id, unit.id, "apply", 0.6, "学生自述", source="student")
    assert r_student["state"].confidence == pytest.approx(0.72)
    assert r_student["claim"].meta.get("source") == "student"
    ev = r_student["event"]
    assert ev.payload.get("source") == "student" and ev.payload.get("confidence") == pytest.approx(0.72)


def test_migration_skips_same_name_but_different_meaning(db, samples):
    """同名异义保护：规范名相同但描述语义差异很大时不做跨课程迁移。"""
    from edutrace.memory.migration import migrate_prior_knowledge

    src = _new_course(db, title="同名词源课程", focus="栈", depth="apply", samples=samples)
    unit = db.query(KnowledgeUnit).filter_by(course_id=src.id, title="栈").first()
    now = utcnow()
    ev = append_event(db, 1, src.id, "answer_submitted", {}, unit_id=unit.id, created_at=now - timedelta(days=1))
    record_evidence(db, 1, src.id, _ev(unit.id, 0.95), event=ev, now=now - timedelta(days=1))
    src.status = "ready"
    db.flush()

    dst = Course(user_id=1, title="同名异义目标课程", goal="", depth="apply", time_budget_minutes=120, status="ready")
    db.add(dst)
    db.flush()
    other = KnowledgeUnit(
        course_id=dst.id, node_id=unit.node_id, title="栈", canonical_name="栈",
        description="一种用于存放燃料的立式圆筒形钢制容器，常见于化工与能源工程领域，与计算机数据结构无关。",
        aliases=[], knowledge_refs=[], learning_objectives=[], prerequisite_unit_ids=[], source_refs=[],
    )
    db.add(other)
    db.flush()
    report = migrate_prior_knowledge(db, 1, dst)
    assert not report["inherited"] and not report["diagnostic_required"]
    assert any("同名异义" in s["reason"] for s in report["skipped"])
    assert db.query(StudentState).filter_by(course_id=dst.id, unit_id=other.id).count() == 0


def test_memory_replay_reconstructs_updates_from_events(db, samples):
    """事件链重放：仅凭 memory_updated 事件即可按公式重建每次掌握度变化与声明版本，不依赖状态表。"""
    from edutrace.memory.replay import validate_memory_replay

    course = _new_course(db, samples=samples)
    unit = db.query(KnowledgeUnit).filter_by(course_id=course.id, title="栈").first()
    t0 = utcnow() - timedelta(days=3)
    # 正常更新 -> 冲突打开 -> 误报恢复
    ev = append_event(db, 1, course.id, "answer_submitted", {}, unit_id=unit.id, created_at=t0)
    record_evidence(db, 1, course.id, _ev(unit.id, 0.96), event=ev, now=t0)
    ev2 = append_event(db, 1, course.id, "answer_submitted", {}, unit_id=unit.id, created_at=t0 + timedelta(days=1))
    record_evidence(db, 1, course.id, _ev(unit.id, 0.0), event=ev2, now=t0 + timedelta(days=1))
    ev3 = append_event(db, 1, course.id, "answer_submitted", {}, unit_id=unit.id, created_at=t0 + timedelta(days=2))
    record_evidence(db, 1, course.id, _ev(unit.id, 0.95), event=ev3, now=t0 + timedelta(days=2))
    ev4 = append_event(db, 1, course.id, "answer_submitted", {}, unit_id=unit.id, created_at=t0 + timedelta(days=2, hours=1))
    record_evidence(db, 1, course.id, _ev(unit.id, 0.55), event=ev4, now=t0 + timedelta(days=2, hours=1))  # 可能保持待验证
    db.flush()
    res = validate_memory_replay(db, course.id)
    assert res["ok"] is True, res["issues"]
    assert res["checked_updates"] == 4
    assert res["groups"] == 1
