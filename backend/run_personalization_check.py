"""个性化教学对照实验（场景 C）：同一学习目标、两名不同学习历史的学习者。

对同一份教材与同一学习目标「掌握哈希表并能应用」，分别模拟：
  - 学习者 A（薄弱型）：先修单元连续答错，掌握度低，先修任务处于学习中；
  - 学习者 B（进阶型）：先修单元全部答对并达到巩固标准，先修任务已完成。
然后比较系统对同一目标任务的：
  1. 下一步推荐（动作、任务、理由、优先级、学习阶段）；
  2. 多跳根因诊断（首要根因、根因列表、诊断计划）；
  3. 同一目标任务的学习材料（动作与掌握度状态）。
验证个性化差异是否来自学习证据与先修关系，而非固定策略。

运行：python -X utf8 backend/run_personalization_check.py
输出：docs/personalization_check_results.json
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

BACKEND = Path(__file__).resolve().parent
ROOT = BACKEND.parent
sys.path.insert(0, str(BACKEND))

TMP = Path(tempfile.gettempdir()) / "opencode" / "personalization_check_data"
shutil.rmtree(TMP, ignore_errors=True)
TMP.mkdir(parents=True, exist_ok=True)
os.environ["EDUTRACE_DATA_DIR"] = str(TMP)
os.environ["EDUTRACE_LLM_PROVIDER"] = "heuristic"  # 本实验验证确定性个性化引擎，不依赖 LLM

from edutrace.db import SessionLocal, init_db  # noqa: E402
from edutrace.models import Assessment, CourseTask, KnowledgeUnit  # noqa: E402
from edutrace.pipeline import build_course_from_files, ensure_user  # noqa: E402
from edutrace.serializers import course_detail  # noqa: E402
from edutrace.tutoring.classroom import create_question, serve_material, submit_answer  # noqa: E402
from edutrace.tutoring.diagnosis import diagnose_task  # noqa: E402
from edutrace.tutoring.scheduler import next_recommendation  # noqa: E402

OUT = ROOT / "docs" / "personalization_check_results.json"
SAMPLE = BACKEND / "sample_data"
FILES = [
    {"filename": "教材A_数据结构理论.md", "content": (SAMPLE / "教材A_数据结构理论.md").read_bytes()},
    {"filename": "教材B_数据结构实践.md", "content": (SAMPLE / "教材B_数据结构实践.md").read_bytes()},
    {"filename": "教材C_数据结构进阶.md", "content": (SAMPLE / "教材C_数据结构进阶.md").read_bytes()},
]


def correct_text(db, task, q, unit):
    a = db.get(Assessment, q["id"])
    if a.question_type == "single_choice":
        return a.answer["key"]
    if a.question_type == "fill_blank":
        return (a.answer.get("accepted") or [unit.title])[0]
    return f"{unit.title}：{unit.description} 例如应用场景与步骤：先分析条件，再用于具体问题，并与先修知识联系比较权衡。"


def answer_task(db, course, task, unit, correct: bool, times: int = 1):
    history = []
    for _ in range(times):
        q = create_question(db, course, task.id)
        if correct:
            resp = correct_text(db, task, q, unit)
        else:
            resp = "Z" if q["question_type"] == "single_choice" else "完全错误的答案，与该概念无关。"
        res = submit_answer(db, course, task.id, q["id"], resp)
        mu = (res.get("memory_updates") or [{}])[0]
        history.append(
            {
                "question_type": q["question_type"], "score": res["evaluation"]["score"], "result": res["evaluation"]["result"],
                "task_status": res["task_status"], "change_kind": mu.get("change_kind"),
                "before": mu.get("before"), "after": mu.get("after"),
            }
        )
    return history


def run_learner(db, user_id: int, name: str, weak: bool) -> dict:
    ensure_user(db, user_id, name)
    course = build_course_from_files(
        db, user_id, f"{name}的哈希表课程", "掌握哈希表并能应用", "apply", 600, {"focus_topics": ["哈希表"]}, FILES, llm=None,
    )
    db.commit()
    detail = course_detail(db, course)
    tasks = {t["id"]: t for t in detail["tasks"]}
    units = {u["id"]: u for u in detail["units"]}
    unit_by_title = {u["title"]: u for u in detail["units"]}
    hash_unit = unit_by_title["哈希表"]
    target = next(t for t in detail["tasks"] if t["unit_id"] == hash_unit["id"] and t["level"] == "apply")
    tdt = db.get(CourseTask, target["id"])
    target_obj = tdt

    # 先修闭包（不含目标单元）
    ancestors = set()
    stack = list(hash_unit["prerequisite_unit_ids"])
    while stack:
        uid = stack.pop()
        if uid in ancestors or uid == hash_unit["id"]:
            continue
        ancestors.add(uid)
        stack.extend(units[uid]["prerequisite_unit_ids"])

    sim_log = []
    for uid in sorted(ancestors):
        ut = units[uid]
        utasks = sorted([t for t in detail["tasks"] if t["unit_id"] == uid], key=lambda x: x["order_index"])
        for t in utasks:
            task_obj = db.get(CourseTask, t["id"])
            unit_obj = db.get(KnowledgeUnit, uid)
            if weak:
                hist = answer_task(db, course, task_obj, unit_obj, correct=False, times=2)
            else:
                # 理解层级一次高可信答对即达到“已通过（掌握度≈0.68）”；应用层级开放题证据可靠性较低（约 0.29），
                # 反复答对直至掌握度≥0.70（巩固并达到扎实水平），模拟“进阶型”学习者
                if t["level"] == "understand":
                    hist = answer_task(db, course, task_obj, unit_obj, correct=True, times=1)
                else:
                    hist = []
                    for _ in range(6):
                        h = answer_task(db, course, task_obj, unit_obj, correct=True, times=1)
                        hist.extend(h)
                        if h and float(h[-1]["after"]["mastery"]) >= 0.70:
                            break
            sim_log.append({"unit": ut["title"], "task": t["title"], "level": t["level"], "answers": hist})
        db.flush()

    rec = next_recommendation(db, course)
    diag = diagnose_task(db, course, target_obj)
    # 对“系统为当前学习者推荐的任务”取自动教学材料，比较同一学习目标下不同学习者被推荐的内容与理由
    rec_task_obj = db.get(CourseTask, rec["task_id"]) if rec.get("task_id") else target_obj
    mat = serve_material(db, course, rec_task_obj.id, action=None)
    db.commit()
    detail_after = course_detail(db, course)
    ancestor_states = []
    for uid in sorted(ancestors):
        ut = units[uid]
        for dim, st in (detail_after["units"] and next(u for u in detail_after["units"] if u["id"] == uid)["states"] or {}).items():
            ancestor_states.append(
                {"unit": ut["title"], "dimension": dim, "mastery": round(st["mastery"], 4),
                 "mastery_at_update": round(st["mastery_at_update"], 4), "confidence": round(st["confidence"], 4),
                 "evidence_count": st["evidence_count"], "conflict": st["conflict"]}
            )
    rec_slim = {
        "action": rec["action"], "action_zh": rec["action_zh"], "task_id": rec.get("task_id"),
        "task_title": (rec.get("task") or {}).get("title"), "task_unit": (rec.get("task") or {}).get("unit_title"),
        "task_level": (rec.get("task") or {}).get("level"), "rationale": rec.get("rationale"),
        "consolidation": rec.get("consolidation"), "mastery_stage": rec.get("mastery_stage"),
        "mastery_stage_zh": rec.get("mastery_stage_zh"), "is_review": rec.get("is_review"),
        "priority_score": (rec.get("priority") or {}).get("score"),
        "components": (rec.get("priority") or {}).get("components"),
        "state": {k: rec.get("state", {}).get(k) for k in ("mastery", "mastery_at_update", "confidence", "evidence_count")} if rec.get("state") else None,
    }
    diag_slim = {
        "target_task": diag["task_title"],
        "ancestors_checked": [a["unit_title"] for a in diag["ancestors_checked"]],
        "primary": None if not diag["primary_hypothesis"] else {
            k: diag["primary_hypothesis"].get(k) for k in ("unit_title", "hop", "path", "signals", "signal_zh", "mastery", "mastery_at_update", "confidence", "evidence_count", "score", "hypothesis", "suggested_probe")
        },
        "root_causes": [{"unit_title": rc["unit_title"], "hop": rc["hop"], "signals": rc["signals"], "score": rc["score"], "mastery_at_update": rc["mastery_at_update"]} for rc in diag["root_causes"]],
        "plan": diag["plan"], "summary": diag["summary"],
    }
    return {
        "user_id": user_id, "name": name, "profile": "薄弱型（先修连续答错）" if weak else "进阶型（先修全部答对并达到巩固标准）",
        "course_id": course.id, "unit_count": detail["unit_count"], "task_count": detail["task_count"],
        "simulated_answers": sum(len(x["answers"]) for x in sim_log),
        "ancestor_units": [units[u]["title"] for u in sorted(ancestors)],
        "ancestor_states": ancestor_states,
        "next_recommendation": rec_slim,
        "diagnosis_for_target": diag_slim,
        "recommended_material": {
            "task_id": rec_task_obj.id, "task_title": mat.get("task", {}).get("title"),
            "action": mat.get("action"), "action_zh": mat.get("action_zh"), "title": mat.get("title"),
            "generated_by": mat.get("generated_by"), "rationale": mat.get("rationale"),
            "explanation_excerpt": (mat.get("explanation") or "")[:220],
        },
        "simulation_log": sim_log,
    }


def main():
    init_db()
    db = SessionLocal()
    try:
        a = run_learner(db, 102, "学习者A-薄弱型", weak=True)
        b = run_learner(db, 103, "学习者B-进阶型", weak=False)
        contrast = {
            "same_goal": "掌握哈希表并能应用（apply，聚焦哈希表，3 本样例教材，预算 600 分钟）",
            "same_target_task": "哈希表·应用练习",
            "next_action_differs": a["next_recommendation"]["action"] != b["next_recommendation"]["action"],
            "next_task_differs": a["next_recommendation"]["task_title"] != b["next_recommendation"]["task_title"],
            "primary_root_cause_differs": (a["diagnosis_for_target"]["primary"] or {}).get("unit_title") != (b["diagnosis_for_target"]["primary"] or {}).get("unit_title"),
            "recommended_material_action_differs": a["recommended_material"]["action"] != b["recommended_material"]["action"],
            "A_summary": f"A 下一步：{a['next_recommendation']['action_zh']} → {a['next_recommendation']['task_title']}；根因：{(a['diagnosis_for_target']['primary'] or {}).get('unit_title')}",
            "B_summary": f"B 下一步：{b['next_recommendation']['action_zh']} → {b['next_recommendation']['task_title']}；根因：{(b['diagnosis_for_target']['primary'] or {}).get('unit_title') or '无先修缺口'}",
            "A_material": f"{a['recommended_material']['action_zh']} · {a['recommended_material']['task_title']}",
            "B_material": f"{b['recommended_material']['action_zh']} · {b['recommended_material']['task_title']}",
        }
        out = {"experiment": "个性化教学对照（同一目标、不同学习历史）", "llm_mode": "heuristic（离线确定性，便于验证证据驱动）", "learners": [a, b], "contrast": contrast}
        OUT.write_text(json.dumps(out, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
        print(json.dumps(contrast, ensure_ascii=False, indent=2))
        for item in (a, b):
            print(f"[{item['name']}] answers={item['simulated_answers']} next={item['next_recommendation']['action']} "
                  f"task={item['next_recommendation']['task_title']} diagnosis_primary={(item['diagnosis_for_target']['primary'] or {}).get('unit_title')} "
                  f"material={item['recommended_material']['action_zh']} · {item['recommended_material']['task_title']}")
        print("written", OUT)
    finally:
        db.close()
        shutil.rmtree(TMP, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
