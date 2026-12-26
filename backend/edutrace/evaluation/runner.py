"""一键评测入口：运行三引擎评测并输出 JSON + Markdown 报告。"""
from __future__ import annotations

import json
import platform
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from ..config import PROJECT_ROOT
from .curriculum_evaluation import run_curriculum_evaluation
from .kg_evaluation import run_kg_evaluation
from .memory_evaluation import run_memory_evaluation

DEFAULT_OUTPUT_DIR = PROJECT_ROOT / "docs"

PREDICTOR_LABELS = {
    "Ours": "Ours 长期记忆引擎（BKT + 半衰期遗忘 + 复习延长）",
    "B1_BKT_no_forget": "B1 纯 BKT（不建模遗忘）",
    "B0_running_avg": "B0 带先验累计平均",
}
CONFLICT_LABELS = {
    "conflict_detection_rate": "矛盾检出率（高→低 / 误报 / 低→高 场景第 3 次作答即触发冲突）",
    "high_to_low_confirmed_rate": "高→低 二次失败后确认低掌握（冲突关闭且掌握度 <0.40）",
    "false_alarm_recovery_rate": "冲突期再次答对 → 判定误报并恢复高掌握（>0.60）",
    "low_to_high_confirmed_rate": "低→高 二次答对后确认新状态（冲突关闭且掌握度显著上升）",
    "weak_evidence_specificity": "低可信证据不触发冲突（特异性）",
    "claim_lifecycle_and_audit_integrity": "声明版本连续 + 唯一生效声明 + 事件审计一致比例",
}


def run_all(output_dir: Optional[Path] = None) -> Tuple[Dict[str, Any], Path, Path]:
    out_dir = Path(output_dir) if output_dir else DEFAULT_OUTPUT_DIR
    out_dir.mkdir(parents=True, exist_ok=True)

    kg = run_kg_evaluation()
    curriculum = run_curriculum_evaluation()
    memory = run_memory_evaluation()

    results: Dict[str, Any] = {
        "meta": {
            "name": "EduTrace V2 引擎评测",
            "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "python": platform.python_version(),
            "note": "离线规则模式运行；配置可用 LLM 后重新运行会把 Ours 的 LLM 语义判别分支纳入。",
        },
        "kg": kg,
        "curriculum": curriculum,
        "memory": memory,
    }
    json_path = out_dir / "eval_results.json"
    md_path = out_dir / "eval_results.md"
    json_path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    md_path.write_text(render_markdown(results), encoding="utf-8")
    return results, json_path, md_path


def _md_table(headers, rows) -> str:
    lines = ["| " + " | ".join(str(h) for h in headers) + " |", "|" + "|".join(["---"] * len(headers)) + "|"]
    for r in rows:
        lines.append("| " + " | ".join(str(x) for x in r) + " |")
    return "\n".join(lines)


def render_markdown(results: Dict[str, Any]) -> str:
    meta = results["meta"]
    lines = []
    lines.append("# EduTrace V2 评测结果")
    lines.append("")
    lines.append(f"- 生成时间：{meta['generated_at']}（Python {meta['python']}）")
    lines.append(f"- 说明：{meta['note']}")
    lines.append("- 原始数据：`docs/eval_results.json`；重新生成：`python backend/run_eval.py`。")
    lines.append("")

    # ---------------- 知识引擎 ----------------
    kg = results["kg"]
    lines.append("## 1. 知识引擎：实体对齐消融与来源可追溯")
    lines.append("")
    lines.append(
        f"语料为内置 3 本数据结构教材（理论/实践/进阶），金标准为每本节标题级知识单元"
        f"（共 {sum(kg['gold']['unit_counts'].values())} 个）与 {len(kg['gold']['alignment_clusters'])} 个跨教材同一知识身份簇"
        f"（可组成 {kg['gold']['gold_positive_pairs']} 个正例对）。"
    )
    lines.append("")
    lines.append("### 1.1 对齐与图谱规模（消融对比）")
    lines.append("")
    rows = []
    for t in kg["table"]:
        rows.append([
            t["name"], f"{t['精确实体对齐 P']:.3f}", f"{t['R']:.3f}", f"{t['F1']:.3f}",
            t["误合并对数"], t["图节点数"], t["图边数"], f"{t['来源可追溯率'] * 100:.1f}%",
        ])
    lines.append(_md_table(["方案", "对齐 P", "对齐 R", "对齐 F1", "误合并对数", "节点数", "边数", "来源可追溯率"], rows))
    lines.append("")
    lines.append("各方案说明：")
    for v in kg["variants"]:
        lines.append(f"- **{v['name']}**：{v['desc']}（本次 LLM 实际参与：{'是' if v['llm_used'] else '否'}）")
    for note in kg.get("notes", []):
        lines.append(f"- 注：{note}")
    lines.append("")

    ours = next(v for v in kg["variants"] if v["key"] == "Ours")
    ex = ours["extraction"]
    lines.append("### 1.2 知识单元抽取质量（各方案共用同一抽取器）")
    lines.append("")
    lines.append(
        f"- 单元级实体抽取：P = {ex['precision']:.3f}，R = {ex['recall']:.3f}，F1 = {ex['f1']:.3f}"
        f"（TP={ex['tp']}，FP={ex['fp']}，FN={ex['fn']}）；按节标题金标准统计，三本教材均全部命中。"
    )
    tr = ours["traceability"]
    lines.append(
        f"- 来源可追溯：{tr['valid_chunk_quote_sources']}/{tr['total_sources']} 条来源的引文可在对应片段中定位"
        f"（{tr['source_traceability_rate'] * 100:.1f}%）；{tr['unit_nodes_with_source']}/{tr['unit_nodes']} 个单元级节点至少有一条来源"
        f"（{tr['unit_source_coverage'] * 100:.1f}%）。"
    )
    lines.append(
        f"- 多教材融合后保留多表述：{tr['multi_document_nodes']} 个节点来自 ≥2 本教材，其中 "
        f"{tr['multi_document_nodes_with_multiple_expressions']} 个保留了 ≥2 份不同来源的表述（expressions）。"
    )
    lines.append("")
    if tr.get("multi_document_examples"):
        ex_rows = [
            [e["name"], e["documents"], e["expressions"], e["distinct_expressions"], (e.get("example") or "").replace("|", "/")]
            for e in tr["multi_document_examples"]
        ]
        lines.append(_md_table(["融合节点", "来源教材数", "保留表述数", "不同(教材,表述)数", "其中一份表述（节选）"], ex_rows))
        lines.append("")
    lines.append("### 1.3 金标准知识身份簇对齐情况")
    lines.append("")
    rows = []
    for i, cluster in enumerate(kg["gold"]["alignment_clusters"]):
        label = " = ".join(f"{c[0].split('_')[0]}·{c[1]}" for c in cluster)
        row = [label]
        for v in kg["variants"]:
            ok = v["clusters"][i]["merged"]
            row.append("✅ 合并" if ok else "❌ 分裂")
        rows.append(row)
    lines.append(_md_table(["金标准簇"] + [v["name"] for v in kg["variants"]], rows))
    lines.append("")

    # ---------------- 课程引擎 ----------------
    cur = results["curriculum"]
    lines.append("## 2. 课程引擎：目标覆盖、先修约束与时间预算")
    lines.append("")
    lines.append(
        f"同一份 3 教材融合后的知识单元目录（{len(cur['catalog'])} 个单元）分别交给三个编排器，"
        "覆盖 6 个学习目标/深度/预算场景。"
    )
    lines.append("")
    lines.append("### 2.1 汇总指标")
    lines.append("")
    rows = []
    for t in cur["table"]:
        rows.append([
            t["name"], f"{t['平均目标覆盖率'] * 100:.1f}%", f"{t['平均先修违规率'] * 100:.1f}%",
            f"{t['平均先修闭包完整率'] * 100:.1f}%", f"{t['平均时间偏差'] * 100:.1f}%",
            f"{t['预算可行率'] * 100:.0f}%", t["先修违规总数"],
        ])
    lines.append(_md_table(["编排器", "平均目标覆盖率", "平均先修违规率", "平均先修闭包完整率", "平均时间偏差", "预算可行率", "先修违规总数"], rows))
    lines.append("")
    lines.append("### 2.2 分场景明细")
    lines.append("")
    rows = []
    for sc in cur["scenarios"]:
        s = sc["scenario"]
        focus = "、".join(s["focus"]) if s["focus"] else "（全课程）"
        for key in ["B0_TOC", "B1_GREEDY", "Ours"]:
            m = sc["systems"][key]
            rows.append([
                f"{s['id']} {s['name']}（目标：{focus}；深度：{s['depth']}；预算：{s['budget']} 分钟）",
                {"B0_TOC": "B0 目录顺序", "B1_GREEDY": "B1 目标直选", "Ours": "Ours 自主编排"}[key],
                f"{m['goal_coverage'] * 100:.0f}%", f"{m['prereq_violation_rate'] * 100:.0f}%",
                f"{m['time_deviation'] * 100:.0f}%", m["total_minutes"], "是" if m["feasible"] else "否",
            ])
    lines.append(_md_table(["场景", "编排器", "目标覆盖率", "先修违规率", "时间偏差", "总时长(分钟)", "预算可行"], rows))
    lines.append("")
    lines.append("Ours 分场景纳入单元（按实际学习顺序）：")
    for sc in cur["scenarios"]:
        ours_m = sc["systems"]["Ours"]
        lines.append(f"- {sc['scenario']['id']} {sc['scenario']['name']}：{' → '.join(ours_m['included_titles']) or '（空）'}")
    lines.append("")

    # ---------------- 记忆引擎 ----------------
    mem = results["memory"]
    trk = mem["tracking"]
    lines.append("## 3. 记忆引擎：掌握度追踪、遗忘校准与冲突消解")
    lines.append("")
    lines.append(
        f"合成数据：{trk['config']['learners']} 名模拟学习者 × {trk['config']['skills_per_learner']} 个知识单元 × "
        f"{trk['config']['steps_per_learner']} 次作答，共 {trk['config']['evidence_records']} 条证据记录；"
        f"真实潜在掌握度均值 {trk['mean_theta']:.3f}，掌握率(≥0.70) {trk['positive_rate'] * 100:.1f}%。"
    )
    lines.append("")
    lines.append("### 3.1 追踪精度与遗忘校准（越低越好；掌握判定越高越好）")
    lines.append("")
    rows = []
    for key in ["B0_running_avg", "B1_BKT_no_forget", "Ours"]:
        p = trk["predictors"][key]
        rows.append([
            PREDICTOR_LABELS[key], f"{p['tracking_mae']:.4f}", f"{p['tracking_rmse']:.4f}",
            f"{p['mastery_classification']['accuracy'] * 100:.1f}%",
            f"{p['mastery_classification']['f1']:.3f}",
            f"{p['long_gap_pre_mae']:.4f}", f"{p['long_gap_pre_bias']:+.4f}",
        ])
    lines.append(_md_table(["方法", "追踪 MAE", "追踪 RMSE", "掌握判定准确率", "掌握判定 F1", "长间隔作答前校准 MAE", "长间隔预测偏差"], rows))
    lines.append("")
    lines.append(
        f"长间隔事件（同一单元两次作答间隔 ≥7 天）共 {trk['config']['long_gap_events']} 次。"
        "长间隔校准 MAE = 作答前预测的已衰减掌握度与真实衰减后潜在掌握度的平均绝对误差；"
        "偏差为负表示低估、为正表示高估。"
    )
    lines.append("")
    c = mem["conflict"]
    lines.append("### 3.2 冲突检测、确认与声明生命周期")
    lines.append("")
    lines.append(
        f"脚本化序列共 {c['config']['total_sequences']} 条（4 种情形 × {c['config']['sequences_per_scenario']} 条）。"
    )
    lines.append("")
    rows = []
    for k, label in CONFLICT_LABELS.items():
        rows.append([label, f"{c['summary'][k] * 100:.1f}%"])
    lines.append(_md_table(["指标", "结果"], rows))
    lines.append("")
    rows = []
    for k, d in c["detail"].items():
        rows.append([
            k, d["n"], d["detected"],
            d["outcome_ok"] if d.get("outcome_ok") is not None else "—",
            d["no_conflict_ok"] if d.get("no_conflict_ok") is not None else "—",
            d["audit_ok"], f"{d['mean_final_mastery']:.4f}",
        ])
    lines.append(_md_table(["情形", "序列数", "检出冲突", "结果正确", "未误报", "审计一致", "最终掌握度均值"], rows))
    lines.append("")
    lines.append("> 说明：以上为确定性随机种子下的合成数据评测，用于验证机制有效性与消融差异，不代表真实教学效果；所有指标均可通过 `python backend/run_eval.py` 复现。")
    lines.append("")
    return "\n".join(lines)
