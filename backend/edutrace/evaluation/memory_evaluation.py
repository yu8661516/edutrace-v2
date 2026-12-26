"""长期记忆引擎评测。

两部分（全部为确定性随机种子生成的可复现合成数据，不依赖真实学生隐私数据）：

A. 掌握度追踪与遗忘校准（100 名模拟学习者 × 2 个知识单元 × 12 次作答 = 1200 条证据记录）
   - 真实潜在掌握度按“间隔衰减 + 作答后学习/遗忘”演化（真实遗忘为指数衰减，时间常数 18 天，
     与引擎使用的半衰期启发式不是同一公式，避免“用答案考答案”）；
   - 对比：Ours（BKT + 证据加权 + 半衰期遗忘 + 复习次数延长半衰期）、
           B1_BKT_no_forget（纯 BKT，不建模遗忘）、
           B0_running_avg（带先验的累计平均分，不区分证据可靠性也不衰减）；
   - 指标：追踪 MAE / RMSE（越低越好）、掌握判定(>=0.70) 准确率、
           长间隔(>=7 天)作答前的遗忘校准 MAE（预测值 vs 衰减后的真实潜在掌握度）。

B. 冲突检测与消解（120 条脚本化序列，4 种情形各 30 条）
   - high_to_low       : 连续答对建立高掌握后出现高可信失败 -> 应打开冲突并在第二次失败后关闭冲突、掌握度显著下降（低于 0.40）；
   - false_alarm       : 冲突期间再次答对 -> 应判定为误报、关闭冲突并恢复高掌握（> 0.60）；
   - low_to_high       : 连续失败后突然高可信答对 -> 应打开冲突并在第二次答对后关闭冲突、掌握度较打开时显著上升；
   - weak_evidence     : 高掌握后出现低可信度（证据强度/评分置信度低）的失败 -> 不应触发冲突；
   - 同时校验声明版本连续性、唯一生效声明与事件审计一致性。
"""
from __future__ import annotations

import math
import random
import tempfile
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, List, Tuple

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from ..memory.engine import record_evidence, view_state
from ..memory.event_store import append_event
from ..memory.knowledge_tracing import bkt_update
from ..models import Base, Course, LearningEvent, MemoryClaim, User
from ..utils import clamp
from .db_utils import close_eval_session, make_eval_session
from .metrics import binary_metrics, mae, mean, rmse, safe_div

SEED = 20261225
N_LEARNERS = 100
N_STEPS = 12
TRUE_FORGET_TAU_DAYS = 18.0
CONFLICT_N = 30


def _score_result(score: float) -> str:
    return "correct" if score >= 0.75 else "partial" if score >= 0.35 else "incorrect"


def _answer(session: Session, user_id: int, course_id: int, unit_id: int, score: float, when: datetime,
            strength: float = 1.0, gc: float = 0.97) -> dict:
    ev = append_event(
        session, user_id, course_id, "answer_submitted", {"score": score, "synthetic": True},
        unit_id=unit_id, created_at=when,
    )
    return record_evidence(
        session, user_id, course_id,
        {
            "unit_id": unit_id,
            "dimension": "understand",
            "score": score,
            "evidence_strength": strength,
            "grading_confidence": gc,
            "result": _score_result(score),
        },
        event=ev, now=when,
    )


# --------------------------------------------------------------------------- #
# A. 追踪与遗忘校准
# --------------------------------------------------------------------------- #
def _tracking_evaluation(session: Session) -> dict:
    rng = random.Random(SEED)
    t0 = datetime(2026, 1, 1, 8, 0, 0)
    course_id = 1
    records: List[dict] = []

    for learner in range(N_LEARNERS):
        user_id = 100 + learner
        session.add(User(id=user_id, name=f"sim-{learner}"))
    session.flush()

    for learner in range(N_LEARNERS):
        user_id = 100 + learner
        theta = {1: rng.uniform(0.05, 0.92), 2: rng.uniform(0.05, 0.92)}
        last_seen: Dict[int, datetime] = {}
        m_bkt = {1: 0.30, 2: 0.30}
        avg_sum = {1: 0.30 * 2, 2: 0.30 * 2}
        avg_n = {1: 2, 2: 2}
        current_time = t0 + timedelta(days=rng.uniform(0, 5))
        for step in range(N_STEPS):
            skill = 1 if step % 2 == 0 else 2
            if last_seen.get(skill) is None:
                gap = 0.0
                current_time = current_time + timedelta(days=rng.uniform(0.2, 0.8))
            else:
                # 偶发长假（模拟多日未学习），其余为日常间隔
                if rng.random() < 0.22:
                    current_time = current_time + timedelta(days=rng.uniform(7.5, 15.0))
                else:
                    current_time = current_time + timedelta(days=rng.uniform(0.4, 1.4))
                gap = max(0.0, (current_time - last_seen[skill]).total_seconds() / 86400.0)
            last_seen[skill] = current_time

            # 真实遗忘（指数衰减到基线 0.03）+ 噪声观测 + 作答后的学习/挫折更新
            theta_pre = 0.03 + max(0.0, theta[skill] - 0.03) * math.exp(-gap / TRUE_FORGET_TAU_DAYS)
            p_correct = clamp(theta_pre + rng.gauss(0.0, 0.10), 0.03, 0.97)
            score = 1.0 if rng.random() < p_correct else 0.0
            if score >= 0.75:
                theta_after = theta_pre + (1.0 - theta_pre) * 0.22
            else:
                theta_after = max(0.03, theta_pre * 0.82)
            theta[skill] = theta_after

            # Ours：完整长期记忆引擎
            mem = _answer(session, user_id, course_id, skill, score, current_time)
            ours_pre = float(mem["before"]["mastery"])
            ours_after = float(view_state(mem["state"], current_time)["mastery"])

            # B1：纯 BKT，无遗忘
            bkt_pre = m_bkt[skill]
            m_bkt[skill] = bkt_update(m_bkt[skill], score, 0.97)
            bkt_after = m_bkt[skill]

            # B0：带先验累计平均
            avg_pre = avg_sum[skill] / avg_n[skill]
            avg_sum[skill] += score
            avg_n[skill] += 1
            avg_after = avg_sum[skill] / avg_n[skill]

            records.append(
                {
                    "gap": gap,
                    "theta_pre": theta_pre,
                    "theta_after": theta_after,
                    "pre": {"Ours": ours_pre, "B1_BKT_no_forget": bkt_pre, "B0_running_avg": avg_pre},
                    "after": {"Ours": ours_after, "B1_BKT_no_forget": bkt_after, "B0_running_avg": avg_after},
                }
            )
    session.flush()

    predictors = ["B0_running_avg", "B1_BKT_no_forget", "Ours"]
    long_gap = [r for r in records if r["gap"] >= 7.0]
    ys = [r["theta_after"] for r in records]
    labels = [y >= 0.70 for y in ys]

    out = {}
    for p in predictors:
        after = [r["after"][p] for r in records]
        pre_long = [r["pre"][p] for r in long_gap]
        target_long = [r["theta_pre"] for r in long_gap]
        out[p] = {
            "tracking_mae": round(mae(after, ys), 4),
            "tracking_rmse": round(rmse(after, ys), 4),
            "mastery_classification": binary_metrics([x >= 0.70 for x in after], labels),
            "long_gap_pre_mae": round(mae(pre_long, target_long), 4) if long_gap else 0.0,
            "long_gap_pre_bias": round(mean([x - y for x, y in zip(pre_long, target_long)]), 4) if long_gap else 0.0,
        }
    return {
        "config": {
            "learners": N_LEARNERS,
            "skills_per_learner": 2,
            "steps_per_learner": N_STEPS,
            "evidence_records": len(records),
            "true_forget_tau_days": TRUE_FORGET_TAU_DAYS,
            "long_gap_events": len(long_gap),
            "gap_definition": "同一知识单元两次作答之间的间隔天数（>=7 天记为长间隔）",
            "seed": SEED,
        },
        "predictors": out,
        "averages": {p: {"average_prediction": round(mean(r["after"][p] for r in records), 4)} for p in predictors},
        "mean_theta": round(mean(ys), 4),
        "positive_rate": round(mean(1.0 if y >= 0.70 else 0.0 for y in ys), 4),
    }


# --------------------------------------------------------------------------- #
# B. 冲突检测与消解
# --------------------------------------------------------------------------- #
def _conflict_evaluation(session: Session) -> dict:
    course_id = 2
    base = datetime(2026, 3, 1, 9, 0, 0)

    def day(i: int) -> datetime:
        return base + timedelta(days=i)

    scenarios = {
        "high_to_low": {"n": CONFLICT_N, "detected": 0, "outcome_ok": 0, "audit_ok": 0, "final_mastery": []},
        "false_alarm": {"n": CONFLICT_N, "detected": 0, "outcome_ok": 0, "audit_ok": 0, "final_mastery": []},
        "low_to_high": {"n": CONFLICT_N, "detected": 0, "outcome_ok": 0, "audit_ok": 0, "final_mastery": []},
        "weak_evidence": {"n": CONFLICT_N, "detected": 0, "no_conflict_ok": 0, "audit_ok": 0, "final_mastery": []},
    }
    next_user = 1000

    def check_audit(user_id: int, expected_conflicts: int, expected_resolves: int) -> bool:
        claims = (
            session.query(MemoryClaim)
            .filter_by(user_id=user_id, course_id=course_id, unit_id=1, dimension="understand")
            .order_by(MemoryClaim.version)
            .all()
        )
        if not claims:
            return False
        versions = [c.version for c in claims]
        contiguous = versions == list(range(1, len(versions) + 1))
        open_status = [c for c in claims if c.status in {"active", "disputed"}]
        exactly_one_open = len(open_status) == 1 and open_status[0].status == "active"
        ev_types = [
            e.event_type
            for e in session.query(LearningEvent).filter_by(user_id=user_id, course_id=course_id).all()
        ]
        conflicts = sum(1 for t in ev_types if t == "memory_conflict")
        resolves = sum(1 for t in ev_types if t == "memory_conflict_resolved")
        return bool(contiguous and exactly_one_open and conflicts == expected_conflicts and resolves == expected_resolves)

    for i in range(CONFLICT_N):
        # ---- high_to_low ----
        uid = next_user
        next_user += 1
        session.add(User(id=uid, name=f"c-hl-{i}"))
        session.flush()
        _answer(session, uid, course_id, 1, 0.97, day(0))
        _answer(session, uid, course_id, 1, 0.95, day(1))
        r3 = _answer(session, uid, course_id, 1, 0.0, day(2))
        m_open = float(r3["state"].mastery)  # ORM 对象会被后续更新复用，先快照
        r4 = _answer(session, uid, course_id, 1, 0.02, day(3))
        sc = scenarios["high_to_low"]
        sc["detected"] += 1 if r3["conflict_opened"] else 0
        # 二次失败 -> 冲突关闭、声明收敛到低掌握，且掌握度较“刚打开冲突时”明显下降
        ok = (
            r4["change_kind"] == "conflict_confirmed"
            and not r4["state"].conflict
            and r4["state"].mastery <= m_open - 0.15
            and r4["state"].mastery < 0.40
        )
        sc["outcome_ok"] += 1 if ok else 0
        sc["final_mastery"].append(round(r4["state"].mastery, 4))
        sc["audit_ok"] += 1 if check_audit(uid, 1, 1) else 0

        # ---- false_alarm ----
        uid = next_user
        next_user += 1
        session.add(User(id=uid, name=f"c-fa-{i}"))
        session.flush()
        _answer(session, uid, course_id, 1, 0.97, day(0))
        _answer(session, uid, course_id, 1, 0.95, day(1))
        r3 = _answer(session, uid, course_id, 1, 0.0, day(2))
        m_open = float(r3["state"].mastery)
        r4 = _answer(session, uid, course_id, 1, 0.97, day(3))
        sc = scenarios["false_alarm"]
        sc["detected"] += 1 if r3["conflict_opened"] else 0
        ok = (
            r4["change_kind"] == "conflict_false_alarm"
            and not r4["state"].conflict
            and r4["state"].mastery >= m_open + 0.05
            and r4["state"].mastery > 0.60
        )
        sc["outcome_ok"] += 1 if ok else 0
        sc["final_mastery"].append(round(r4["state"].mastery, 4))
        sc["audit_ok"] += 1 if check_audit(uid, 1, 1) else 0

        # ---- low_to_high ----
        uid = next_user
        next_user += 1
        session.add(User(id=uid, name=f"c-lh-{i}"))
        session.flush()
        _answer(session, uid, course_id, 1, 0.03, day(0))
        _answer(session, uid, course_id, 1, 0.02, day(1))
        r3 = _answer(session, uid, course_id, 1, 0.97, day(2))
        m_open = float(r3["state"].mastery)
        r4 = _answer(session, uid, course_id, 1, 0.96, day(3))
        sc = scenarios["low_to_high"]
        sc["detected"] += 1 if r3["conflict_opened"] else 0
        # 二次答对 -> 冲突关闭、新声明生效，且掌握度较“刚打开冲突时”显著上升（方向一致，不要求一步达到掌握标准）
        ok = (
            r4["change_kind"] == "conflict_confirmed"
            and not r4["state"].conflict
            and r4["state"].mastery >= m_open + 0.10
            and r4["state"].mastery > 0.25
        )
        sc["outcome_ok"] += 1 if ok else 0
        sc["final_mastery"].append(round(r4["state"].mastery, 4))
        sc["audit_ok"] += 1 if check_audit(uid, 1, 1) else 0

        # ---- weak_evidence ----
        uid = next_user
        next_user += 1
        session.add(User(id=uid, name=f"c-wk-{i}"))
        session.flush()
        _answer(session, uid, course_id, 1, 0.97, day(0))
        _answer(session, uid, course_id, 1, 0.95, day(1))
        r3 = _answer(session, uid, course_id, 1, 0.0, day(2), strength=0.2, gc=0.5)
        sc = scenarios["weak_evidence"]
        sc["detected"] += 1 if r3["conflict_opened"] else 0
        sc["no_conflict_ok"] += 1 if not r3["conflict_opened"] and not r3["state"].conflict else 0
        sc["final_mastery"].append(round(r3["state"].mastery, 4))
        sc["audit_ok"] += 1 if check_audit(uid, 0, 0) else 0

    session.flush()

    hl = scenarios["high_to_low"]
    fa = scenarios["false_alarm"]
    lh = scenarios["low_to_high"]
    wk = scenarios["weak_evidence"]
    total_detectable = (hl["n"] + fa["n"] + lh["n"]) * 1  # 每条高-低/低-高序列均在第 3 次作答出现矛盾
    total_audit = sum(s["n"] for s in scenarios.values())
    audit_ok = sum(s["audit_ok"] for s in scenarios.values())
    summary = {
        "conflict_detection_rate": round(safe_div(hl["detected"] + fa["detected"] + lh["detected"], total_detectable), 4),
        "high_to_low_confirmed_rate": round(safe_div(hl["outcome_ok"], hl["n"]), 4),
        "false_alarm_recovery_rate": round(safe_div(fa["outcome_ok"], fa["n"]), 4),
        "low_to_high_confirmed_rate": round(safe_div(lh["outcome_ok"], lh["n"]), 4),
        "weak_evidence_specificity": round(safe_div(wk["no_conflict_ok"], wk["n"]), 4),
        "claim_lifecycle_and_audit_integrity": round(safe_div(audit_ok, total_audit), 4),
        "total_sequences": total_audit,
    }
    detail = {
        k: {
            "n": v["n"],
            "detected": v["detected"],
            "outcome_ok": v.get("outcome_ok"),
            "no_conflict_ok": v.get("no_conflict_ok"),
            "audit_ok": v["audit_ok"],
            "mean_final_mastery": round(mean(v["final_mastery"]), 4),
        }
        for k, v in scenarios.items()
    }
    return {"config": {"sequences_per_scenario": CONFLICT_N, "total_sequences": total_audit, "seed": SEED}, "summary": summary, "detail": detail}


def run_memory_evaluation() -> dict:
    session, engine, tmp = make_eval_session("edutrace_eval_mem_")
    try:
        session.add(Course(id=1, user_id=100, title="追踪评测", goal="", depth="understand", time_budget_minutes=60))
        session.add(Course(id=2, user_id=1000, title="冲突评测", goal="", depth="understand", time_budget_minutes=60))
        session.flush()
        tracking = _tracking_evaluation(session)
        conflict = _conflict_evaluation(session)
    finally:
        close_eval_session(session, engine, tmp)
    return {"tracking": tracking, "conflict": conflict}
