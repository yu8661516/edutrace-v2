"""真实 LLM（OpenAI 兼容 / DeepSeek）接入验证脚本。

运行（需先在环境中配置 LLM API Key，不写入代码库）：
    $env:EDUTRACE_LLM_API_KEY="sk-..."
    $env:EDUTRACE_LLM_BASE_URL="https://api.deepseek.com"
    $env:EDUTRACE_LLM_MODEL="deepseek-chat"
    python -X utf8 backend/run_llm_validation.py

验证内容：
  1. 真实教材 A（OpenStax Principles of Economics 2e Ch1-2，未经预处理）→ LLM 抽取 + 融合 + 编排
  2. 多教材融合（真实教材 A + LibreTexts Principles of Microeconomics Curtis & Irvine Ch1-2）
  3. 跨学科真实教材 C（OpenStax Psychology 2e Ch1）
  4. 教学闭环实测：材料生成 / 出题 / 主观题 LLM 评分 vs 规则评分 / 课程问答
  5. 困难实体对齐基准（同义异名、同名异义、上下位/相关但不等价）：规则基线 vs LLM 判别
  6. 记录 LLM 实际调用次数、失败/回退情况（来自 LLMClient 计数器与文档/评测元数据）

结果写入 docs/llm_validation_results.json（使用独立临时数据库，不污染演示库）。
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

BACKEND = Path(__file__).resolve().parent
ROOT = BACKEND.parent
sys.path.insert(0, str(BACKEND))

TMP_DIR = Path(tempfile.gettempdir()) / "opencode" / "llm_validation_data"
shutil.rmtree(TMP_DIR, ignore_errors=True)
TMP_DIR.mkdir(parents=True, exist_ok=True)
os.environ["EDUTRACE_DATA_DIR"] = str(TMP_DIR)
os.environ.setdefault("EDUTRACE_LLM_PROVIDER", "auto")

from edutrace.assessment.evaluators import evaluate_assessment  # noqa: E402
from edutrace.assessment.generator import generate_assessment  # noqa: E402
from edutrace.db import SessionLocal, init_db  # noqa: E402
from edutrace.knowledge.fusion import _llm_judge_merge, fusion_score  # noqa: E402
from edutrace.knowledge.ontology import normalize_node_type  # noqa: E402
from edutrace.llm import get_llm  # noqa: E402
from edutrace.models import Assessment, Course, KnowledgeNode, utcnow  # noqa: E402
from edutrace.pipeline import build_course_from_files  # noqa: E402
from edutrace.serializers import course_detail  # noqa: E402
from edutrace.tutoring.classroom import create_question, serve_material, submit_answer  # noqa: E402
from edutrace.tutoring.qa import answer_question  # noqa: E402
from edutrace.utils import name_similarity  # noqa: E402

MAT = BACKEND / "eval_materials"
MATERIALS = {
    "econ": MAT / "openstax_principles-economics-2e_ch1-2.txt",
    "micro_curtis": MAT / "libretexts_curtis-irvine_micro_ch1-2.txt",
    "psych": MAT / "openstax_psychology-2e_ch1.txt",
}
OUT = ROOT / "docs" / "llm_validation_results.json"


def llm_delta(before: dict, after: dict) -> dict:
    return {
        "calls": (after.get("calls") or 0) - (before.get("calls") or 0),
        "successes": (after.get("successes") or 0) - (before.get("successes") or 0),
        "failures": (after.get("failures") or 0) - (before.get("failures") or 0),
        "last_error": after.get("last_error"),
    }


def summarize_course(db, course: Course) -> dict:
    d = course_detail(db, course)
    docs = []
    for doc in d["documents"]:
        meta = doc.get("meta") or {}
        fu = meta.get("fusion") or {}
        docs.append(
            {
                "title": doc["title"],
                "doc_type": doc["doc_type"],
                "pages": doc["pages"],
                "chars": doc["chars"],
                "chunks": meta.get("chunk_count"),
                "extraction_mode": meta.get("extraction_mode"),
                "extraction_stats": meta.get("extraction_stats"),
                "fusion": {
                    k: fu.get(k)
                    for k in (
                        "input_entities", "input_relations", "new_nodes", "merged_nodes", "aliases_merged",
                        "relations_added", "relations_merged", "llm_calls", "llm_merges", "llm_rejects",
                        "llm_alias_checks", "unresolved_relations",
                    )
                },
            }
        )
    report = d.get("compile_report") or {}
    return {
        "course_id": course.id,
        "title": d["title"],
        "goal": d["goal"],
        "depth": d["depth"],
        "time_budget_minutes": d["time_budget_minutes"],
        "status": d["status"],
        "extraction_mode": d.get("extraction_mode"),
        "unit_count": d["unit_count"],
        "task_count": d["task_count"],
        "graph_stats": {k: v for k, v in (d.get("graph_stats") or {}).items() if k != "unresolved_relations"},
        "documents": docs,
        "compile_report": {
            k: report.get(k)
            for k in ("coverage_rate", "prerequisite_coverage", "prerequisite_violations", "feasible",
                      "total_estimated_minutes", "warnings", "target_unit_titles", "trimmed_target_unit_titles")
        },
        "units": [
            {"title": u["title"], "estimated_minutes": u["estimated_minutes"], "source_count": u["source_count"],
             "description": (u["description"] or "")[:140], "detail_names": (u.get("detail_names") or [])[:5]}
            for u in d["units"]
        ],
        "tasks": [
            {"title": t["title"], "level": t["level"], "category": t["category"], "estimated_minutes": t["estimated_minutes"],
             "mastery_stage_zh": t.get("mastery_stage_zh"), "prerequisites": [p["title"] for p in t.get("prerequisites", [])]}
            for t in d["tasks"]
        ],
        "llm": d.get("llm"),
    }


def build_one(db, llm, title, goal, files, depth="apply", budget=600, prefs=None) -> dict:
    before = llm.status()
    t0 = time.time()
    try:
        course = build_course_from_files(db, 1, title, goal, depth, budget, prefs or {"focus_topics": []}, files, llm=llm)
        db.commit()
        summary = summarize_course(db, course)
        summary["ok"] = True
        summary["elapsed_sec"] = round(time.time() - t0, 1)
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        summary = {"ok": False, "error": f"{type(exc).__name__}: {exc}", "elapsed_sec": round(time.time() - t0, 1)}
    after = llm.status()
    summary["llm_usage"] = llm_delta(before, after)
    print(f"[build] {title}: ok={summary.get('ok')} units={summary.get('unit_count')} nodes={(summary.get('graph_stats') or {}).get('nodes')} "
          f"llm={summary['llm_usage']} elapsed={summary['elapsed_sec']}s", flush=True)
    return summary, (course if summary.get("ok") else None)


def merged_nodes_report(db, course_id: int, limit: int = 40) -> dict:
    nodes = db.query(KnowledgeNode).filter(KnowledgeNode.course_id == course_id).all()
    multi = []
    for n in nodes:
        meta = n.meta or {}
        exprs = meta.get("expressions") or []
        merged_from = meta.get("merged_from") or []
        if len(merged_from) >= 2:
            multi.append(
                {
                    "name": n.name,
                    "aliases": n.aliases or [],
                    "node_type": n.node_type,
                    "decision_reason": meta.get("decision_reason"),
                    "documents": merged_from,
                    "expressions_count": len(exprs),
                    "expressions": [
                        {"doc_id": e.get("document_id"), "desc": (e.get("description") or "")[:160]} for e in exprs[:4]
                    ],
                }
            )
    # 同名但未合并（可能被 LLM 判为同名异义）
    by_key = {}
    for n in nodes:
        key = (n.canonical_name or "").lower()
        by_key.setdefault(key, []).append(n)
    duplicate_names = [
        {"name": v[0].name, "count": len(v), "reasons": [(x.meta or {}).get("decision_reason") for x in v],
         "descriptions": [(x.description or "")[:90] for x in v]}
        for key, v in by_key.items() if len(v) > 1
    ]
    return {"multi_source_nodes": multi[:limit], "multi_source_count": len(multi), "duplicate_name_nodes": duplicate_names[:20]}


def teaching_probe(db, llm, course: Course) -> dict:
    out = {}
    tasks = db.query(Course).filter(Course.id == course.id).first()
    d = course_detail(db, course)
    unit_titles = {u["id"]: u["title"] for u in d["units"]}

    def unit_of(t):
        return unit_titles.get(t["unit_id"], "")

    apply_task = next(
        (t for t in d["tasks"] if t["level"] == "apply" and any(k in unit_of(t).lower() for k in ("budget", "opportunity", "choice", "individual"))),
        None,
    ) or next(
        (t for t in d["tasks"] if t["level"] == "apply" and any(k in unit_of(t).lower() for k in ("scarcity", "economic problem", "what is economics"))),
        None,
    ) or next((t for t in d["tasks"] if t["level"] == "apply" and t["status"] == "not_started"), d["tasks"][0])
    task_id = apply_task["id"]
    unit_title = unit_of(apply_task)

    before = llm.status()
    mat = serve_material(db, course, task_id, action="EXPLAIN", llm=llm)
    db.commit()
    out["material"] = {
        "task": apply_task["title"], "action": mat["action"], "generated_by": mat["generated_by"],
        "llm_generated": mat.get("llm_generated"), "title": mat["title"],
        "explanation": (mat.get("explanation") or "")[:700], "explanation_len": len(mat.get("explanation") or ""),
        "key_points": (mat.get("key_points") or [])[:6], "example": (mat.get("example") or "")[:300],
        "citations_count": len(mat.get("citations") or []), "rationale": (mat.get("rationale") or "")[:160],
    }
    q1 = create_question(db, course, task_id, llm=llm, purpose="practice")
    db.commit()
    a1 = db.get(Assessment, q1["id"])
    out["question_llm"] = {
        "id": a1.id, "question_type": a1.question_type, "evaluator_type": a1.evaluator_type,
        "mode": (a1.meta or {}).get("mode"), "prompt": a1.prompt[:400],
        "options": [o for o in (a1.options or [])][:5], "quality": a1.quality, "rubric": a1.rubric,
    }

    # 主观题评分对比：构造一道确定性简答题（apply 层），分别用规则评分与 LLM 评分
    unit = None
    from edutrace.models import CourseTask, KnowledgeUnit

    task_obj = db.get(CourseTask, task_id)
    unit = db.get(KnowledgeUnit, task_obj.unit_id)
    before_sa = llm.status()
    sa = generate_assessment(db, course, task_obj, unit, purpose="practice", llm=None)
    db.flush()
    responses = {
        "keyword_rich_but_wrong": f"机会成本与{unit.title}有关。{unit.title}就是在做选择时实际花掉的钱，比如买一杯咖啡花了 30 元，所以机会成本就是这 30 元；例如企业购买设备支付的金额就是机会成本，这是应用场景中的步骤和条件。",
        "good_answer": f"机会成本是做出选择时所放弃的次优选择的价值。结合{unit.title}：例如一个人把一下午时间用于打工赚 100 元，就放弃了用这段时间复习功课的机会；决策时应比较所放弃的最佳替代方案的价值，而不是只比较实际支出的钱。",
    }
    cmp = []
    for label, resp in responses.items():
        rule = evaluate_assessment(sa, resp, llm=None)
        llm_res = evaluate_assessment(sa, resp, llm=llm)
        cmp.append(
            {
                "response_label": label, "response": resp[:260],
                "rule": {"score": rule["score"], "result": rule["result"], "grading_method": rule["grading_method"],
                         "feedback": rule["feedback"][:200]},
                "llm": {"score": llm_res["score"], "result": llm_res["result"], "grading_method": llm_res["grading_method"],
                        "feedback": llm_res["feedback"][:240],
                        "rubric_breakdown": [{k: c.get(k) for k in ("id", "score", "met", "reason")} for c in (llm_res.get("rubric_breakdown") or [])]},
            }
        )
    db.flush()
    out["subjective_grading"] = {
        "question": {"id": sa.id, "question_type": sa.question_type, "prompt": sa.prompt[:300],
                     "rubric": [{"id": c.get("id"), "description": c.get("description"), "weight": c.get("weight")} for c in (sa.rubric or [])]},
        "comparisons": cmp, "llm_usage": llm_delta(before_sa, llm.status()),
    }

    # 通过正式 submit_answer 走一次 LLM 评分（若上面的问题为开放题）并记录任务/记忆变化
    before_sub = llm.status()
    good_response = responses["good_answer"]
    try:
        res = submit_answer(db, course, task_id, sa.id, good_response, llm=llm)
        db.commit()
        out["submit_answer_with_llm"] = {
            "evaluation": {k: res["evaluation"].get(k) for k in ("score", "result", "evidence_strength", "grading_method", "grading_confidence", "requires_review", "feedback")},
            "task_status": res["task_status"], "task_completed_now": res["task_completed_now"],
            "memory_update": {k: (res["memory_updates"][0].get(k) if res.get("memory_updates") else None) for k in ("change_kind", "before", "after")},
            "llm_usage": llm_delta(before_sub, llm.status()),
        }
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        out["submit_answer_with_llm"] = {"error": f"{type(exc).__name__}: {exc}"}

    # 课程问答（LLM）：分别用与英文教材同语言的英文问题、以及中文问题测试检索与回答
    before_qa = llm.status()
    qa_en = answer_question(db, course, "What is opportunity cost, and how does it differ from sunk cost?", llm=llm)
    db.commit()
    qa_zh = answer_question(db, course, "什么是机会成本？它与沉没成本有什么区别？", llm=llm)
    db.commit()

    def _qa_view(qa):
        return {
            "mode": qa["mode"], "answer": qa["answer"][:800], "citations_count": len(qa.get("citations") or []),
            "related_units": [u["title"] for u in qa.get("related_units", [])], "memory_note": qa.get("memory_note"),
            "citations": [{"index": c["index"], "document_title": c["document_title"], "section": c.get("section"), "score": c["score"]} for c in (qa.get("citations") or [])[:4]],
        }

    out["qa_en"] = _qa_view(qa_en)
    out["qa_zh"] = _qa_view(qa_zh)
    out["llm_usage"] = llm_delta(before_qa, llm.status())
    out["llm_usage_total"] = llm_delta(before, llm.status())
    print(format_probe(out), flush=True)
    return out


def format_probe(out: dict) -> str:
    return (
        "[teaching] material.generated_by=%s question.mode=%s grading_method(rule)=%s grading_method(llm)=%s qa.mode=%s llm_usage=%s"
        % (
            out["material"]["generated_by"], out["question_llm"]["mode"],
            out["subjective_grading"]["comparisons"][0]["rule"]["grading_method"] if out.get("subjective_grading") else None,
            out["subjective_grading"]["comparisons"][0]["llm"]["grading_method"] if out.get("subjective_grading") else None,
            (out.get("qa_en") or {}).get("mode"), out.get("llm_usage_total"),
        )
    )


HARD_PAIRS = [
    # (A name, A desc, B name, B desc, expected_equivalent, category)
    ("哈希表", "通过哈希函数把关键字映射到数组下标，实现平均 O(1) 查找、插入与删除的数据结构。", "散列表",
     "使用散列函数将键映射到桶中，支持快速查找、插入和删除操作的字典实现。", True, "同义异名（哈希表/散列表）"),
    ("二叉查找树", "左子树所有结点小于根、右子树所有结点大于根的二叉树，支持对数级查找。", "二叉搜索树",
     "一种有序二叉树，任一结点的左子树键值小于该结点，右子树键值大于该结点，可在 O(log n) 平均时间查找。", True, "同义异名（二叉查找树/二叉搜索树）"),
    ("堆栈", "只允许在栈顶进行插入和删除、遵循后进先出原则的线性表。", "栈",
     "一种后进先出（LIFO）的线性数据结构，只能在表的一端压入和弹出元素。", True, "同义异名（堆栈/栈）"),
    ("机会成本", "为了得到某种东西而放弃的次优选择所代表的价值，是衡量决策代价的核心概念。", "opportunity cost",
     "The value of the next best alternative that must be given up when a choice is made.", True, "跨语言同义（机会成本/opportunity cost）"),
    ("堆", "一种满足堆序性质的完全二叉树，常用于实现优先队列，可在 O(log n) 时间内插入与删除最值。", "堆",
     "程序运行时由操作系统维护的一段内存区域，用于动态分配对象的存储空间。", False, "同名异义（数据结构堆/内存堆）"),
    ("函数", "设 A、B 为非空数集，按某种对应法则 f，使 A 中每个元素在 B 中都有唯一确定的元素与之对应。", "函数",
     "编程语言中封装一段可重复调用逻辑的子程序，可接收参数并返回值。", False, "同名异义（数学函数/编程函数）"),
    ("二叉树", "每个结点最多有两棵子树的树形数据结构，具有递归定义与遍历性质。", "二叉搜索树",
     "一种有序二叉树，左子树键值小于根、右子树键值大于根，支持高效查找与插入。", False, "上下位关系（二叉树/二叉搜索树，相关但不等价）"),
    ("栈", "只允许在栈顶插入与删除元素、遵循后进先出的抽象数据结构。", "调用栈",
     "程序运行时用于保存函数调用现场（返回地址、局部变量）的栈式内存区域。", False, "相关但不等价（抽象数据结构栈/运行时调用栈）"),
    ("弹性", "一个经济变量对另一个经济变量变化的敏感程度。", "需求价格弹性",
     "需求量变化百分比与价格变化百分比之比，衡量需求量对价格变化的敏感程度。", False, "上下位关系（弹性/需求价格弹性）"),
    ("进程", "操作系统进行资源分配和调度的独立单位，拥有独立的地址空间。", "线程",
     "进程内部可独立调度执行的基本单元，同一进程的多个线程共享进程地址空间。", False, "相关但不等价（进程/线程）"),
]


def hard_alignment_benchmark(llm) -> dict:
    rows = []
    for name_a, desc_a, name_b, desc_b, expected, category in HARD_PAIRS:
        node_b = KnowledgeNode(
            name=name_b, canonical_name=name_b.lower(), node_type=normalize_node_type("Concept"),
            description=desc_b, aliases=[], is_learning_unit=False,
        )
        node_b.id = -1
        ent = {"name": name_a, "aliases": [], "node_type": normalize_node_type("Concept"), "description": desc_a}
        info = fusion_score(name_a, [], "Concept", " ".join([name_a, desc_a]), node_b)
        name_sim = max(name_similarity(name_a, name_b), 0.0)
        rule_equiv = bool(name_sim >= 0.999 or (info["score"] >= 0.90 and info["name"] >= 0.90))
        before = llm.status()
        judged = _llm_judge_merge(llm, ent, node_b)
        usage = llm_delta(before, llm.status())
        llm_equiv = bool(judged) if judged is not None else None
        rows.append(
            {
                "category": category, "name_a": name_a, "name_b": name_b, "expected_equivalent": expected,
                "fusion_score": info, "rule_baseline_equivalent": rule_equiv,
                "llm_equivalent": llm_equiv, "llm_calls": usage["calls"],
                "rule_correct": rule_equiv == expected, "llm_correct": (llm_equiv == expected) if llm_equiv is not None else False,
            }
        )

    def metrics(key):
        rows_ = rows
        tp = sum(1 for r in rows_ if r["expected_equivalent"] and r[key])
        fp = sum(1 for r in rows_ if not r["expected_equivalent"] and r[key])
        tn = sum(1 for r in rows_ if not r["expected_equivalent"] and not r[key])
        fn = sum(1 for r in rows_ if r["expected_equivalent"] and not r[key])
        precision = tp / (tp + fp) if tp + fp else 0.0
        recall = tp / (tp + fn) if tp + fn else 0.0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        acc = (tp + tn) / len(rows_)
        return {"tp": tp, "fp": fp, "tn": tn, "fn": fn, "precision": round(precision, 3), "recall": round(recall, 3),
                "f1": round(f1, 3), "accuracy": round(acc, 3)}

    return {
        "n_pairs": len(rows),
        "n_equivalent": sum(1 for r in rows if r["expected_equivalent"]),
        "n_not_equivalent": sum(1 for r in rows if not r["expected_equivalent"]),
        "rule_baseline": metrics("rule_baseline_equivalent"),
        "llm_judge": metrics("llm_equivalent"),
        "rows": rows,
        "notes": "规则基线模拟离线融合：别名/规范化名称完全一致，或融合分数≥0.90 且名称相似度≥0.90 且类型兼容；其余不合并。LLM 判别为 _llm_judge_merge 的实际返回。",
    }


def main() -> int:
    llm = get_llm()
    status = llm.status()
    if not status.get("enabled"):
        print("LLM 未启用：请设置 EDUTRACE_LLM_API_KEY / EDUTRACE_LLM_BASE_URL / EDUTRACE_LLM_MODEL 后重跑。")
        return 2
    print("LLM:", {k: status.get(k) for k in ("mode", "model", "base_url")}, flush=True)
    init_db()
    db = SessionLocal()
    started = time.time()
    result = {
        "generated_at": utcnow().isoformat(),
        "llm": {k: status.get(k) for k in ("mode", "model", "base_url", "note")},
        "materials": {
            k: {"file": p.name, "exists": p.exists(), "chars": p.stat().st_size if p.exists() else 0} for k, p in MATERIALS.items()
        },
        "scenario_A_real_textbook": {},
        "scenario_B_multi_textbook": {},
        "scenario_C_cross_discipline": {},
        "teaching_probe": {},
        "hard_alignment_benchmark": {},
    }
    try:
        # 场景 A：真实教材自主建课
        econ_files = [{"filename": "openstax_principles-economics-2e_ch1-2.txt", "content": MATERIALS["econ"].read_bytes()}]
        sum_a, course_a = build_one(db, llm, "真实教材-OpenStax 经济学原理 Ch1-2", "系统掌握稀缺性、机会成本、生产可能性边界与专业化分工", econ_files, depth="apply", budget=600)
        result["scenario_A_real_textbook"] = sum_a
        if course_a is not None:
            result["teaching_probe"] = teaching_probe(db, llm, course_a)

        # 场景 B：两本不同来源的真实教材融合
        two_files = [
            {"filename": "openstax_principles-economics-2e_ch1-2.txt", "content": MATERIALS["econ"].read_bytes()},
            {"filename": "libretexts_curtis-irvine_micro_ch1-2.txt", "content": MATERIALS["micro_curtis"].read_bytes()},
        ]
        sum_b, course_b = build_one(db, llm, "真实多教材融合-经济学（OpenStax + Curtis&Irvine）", "系统掌握经济学基本概念：稀缺性、机会成本、生产可能性与市场", two_files, depth="apply", budget=900)
        if course_b is not None:
            merged = merged_nodes_report(db, course_b.id)
            sum_b["merged_report"] = merged
        result["scenario_B_multi_textbook"] = sum_b

        # 场景 C：跨学科真实教材
        psych_files = [{"filename": "openstax_psychology-2e_ch1.txt", "content": MATERIALS["psych"].read_bytes()}]
        sum_c, course_c = build_one(db, llm, "真实教材-OpenStax 心理学导论 Ch1", "理解心理学的研究对象、历史流派与科学方法", psych_files, depth="understand", budget=300)
        result["scenario_C_cross_discipline"] = sum_c

        # 困难对齐基准
        result["hard_alignment_benchmark"] = hard_alignment_benchmark(llm)
        print("[hard-align]", json.dumps({k: result["hard_alignment_benchmark"][k] for k in ("n_pairs", "rule_baseline", "llm_judge")}, ensure_ascii=False), flush=True)
    finally:
        db.close()
        result["elapsed_sec"] = round(time.time() - started, 1)
        result["llm_final"] = llm.status()
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
        print(f"written {OUT} (elapsed {result['elapsed_sec']}s); llm={ {k: result['llm_final'].get(k) for k in ('calls', 'successes', 'failures', 'last_error')} }")
        shutil.rmtree(TMP_DIR, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
