"""基于先修图谱的多跳根因诊断（图谱 × 长期记忆的算法耦合）。

给定一个学习任务（目标单元 C，某一认知维度），沿先修关系向上回溯最多 max_hops 跳，
读取每个先修单元在当前维度（或可用较低维度）的真实学习证据，形成可排序的根因假设：
  - 未学习 / 无证据（missing_evidence）
  - 掌握度很低（low_mastery）
  - 掌握不牢固（weak_mastery）
  - 存在矛盾证据（conflict）
  - 迁移参考记忆待验证（needs_verification）
  - 已掌握但遗忘风险偏高（forgetting_risk）
并给出建议的诊断探测维度、对应先修任务与学习计划。

规则负责证据与排序（确定性、可审计）；配置 LLM 时仅用于生成自然语言诊断摘要（可回退模板）。
"""
from __future__ import annotations

from datetime import datetime
from typing import Dict, List, Optional

from sqlalchemy.orm import Session

from ..config import DIMENSION_ZH, LEVEL_DIMENSION
from ..memory.engine import get_states_view
from ..models import Course, CourseTask, KnowledgeUnit, utcnow

_HOP_WEIGHT = {1: 1.0, 2: 0.72, 3: 0.5}
_SIGNAL_ZH = {
    "missing_evidence": "尚无学习证据",
    "low_mastery": "掌握度很低",
    "weak_mastery": "掌握不牢固",
    "conflict": "存在矛盾证据",
    "needs_verification": "迁移参考记忆待验证",
    "forgetting_risk": "遗忘风险偏高",
}


def _ancestors(units: Dict[int, KnowledgeUnit], target: KnowledgeUnit, max_hops: int = 2) -> List[dict]:
    """先修关系的 BFS 多跳回溯；返回带跳数与原路径（目标 → … → 先修）的列表。"""
    found: Dict[int, dict] = {}
    queue = [(pid, 1, [target.title]) for pid in (target.prerequisite_unit_ids or []) if pid in units and pid != target.id]
    visited = {target.id}
    while queue:
        pid, hop, path = queue.pop(0)
        if pid in visited or hop > max_hops:
            continue
        visited.add(pid)
        pu = units[pid]
        chain = path + [pu.title]
        if pid not in found or hop < found[pid]["hop"]:
            found[pid] = {"unit": pu, "hop": hop, "path": chain}
        for q in (pu.prerequisite_unit_ids or []):
            if q in units and q not in visited:
                queue.append((q, hop + 1, chain))
    return sorted(found.values(), key=lambda x: (x["hop"], x["unit"].id))


def _hypothesis_text(target_title: str, ancestor_title: str, hop: int, label: str,
                     mastery: float, confidence: float, evidence_count: int, dim_zh: str) -> str:
    prefix = "直接先修知识" if hop == 1 else f"第 {hop} 跳先修知识"
    if label == "尚无学习证据":
        return (
            f"「{ancestor_title}」是「{target_title}」的{prefix}，但当前在「{dim_zh}」维度尚无学习证据"
            f"（未学习或未评估）；在推进「{target_title}」前，建议先确认并补学「{ancestor_title}」。"
        )
    if label == "存在矛盾证据":
        return (
            f"「{ancestor_title}」是「{target_title}」的{prefix}，但其「{dim_zh}」状态存在矛盾证据，"
            f"掌握度尚未稳定；建议先完成该单元的诊断确认，再回到「{target_title}」。"
        )
    return (
        f"「{ancestor_title}」是「{target_title}」的{prefix}，但当前「{dim_zh}」维度{label}"
        f"（掌握度约 {mastery:.0%}，置信度 {confidence:.0%}，{evidence_count} 条证据）；"
        f"这可能是「{target_title}」学习受阻的上游原因，建议先针对「{ancestor_title}」进行诊断与巩固。"
    )


def _llm_summary(llm, target_title: str, task_title: str, root_causes: List[dict]) -> Optional[str]:
    if llm is None or not getattr(llm, "enabled", False):
        return None
    system = (
        "你是 EduTrace 的学习诊断助手。根据给定的目标单元与先修链根因证据，用 2-3 句中文给出诊断性说明，"
        "只能依据提供的数据，不要编造；只输出 JSON：{\"summary\": \"...\"}。"
    )
    lines = []
    for rc in root_causes[:4]:
        lines.append(
            f"- 先修「{rc['unit_title']}」（{rc['hop']} 跳，路径 {' → '.join(rc['path'])}）："
            f"{_SIGNAL_ZH.get(rc['signals'][0], rc['signals'][0])}，掌握度 {rc['mastery']:.0%}，"
            f"置信度 {rc['confidence']:.0%}，证据 {rc['evidence_count']} 条"
        )
    user = (
        f"当前学习任务：{task_title}\n目标单元：{target_title}\n根因假设（按优先级）：\n"
        + ("\n".join(lines) if lines else "先修链未见明显缺口")
        + "\n请给出给学生的诊断摘要与下一步建议。"
    )
    data = llm.chat_json(system, user, temperature=0.2)
    if isinstance(data, dict) and str(data.get("summary") or "").strip():
        return str(data["summary"]).strip()[:400]
    return None


def diagnose_task(
    session: Session,
    course: Course,
    task: CourseTask,
    now: Optional[datetime] = None,
    llm=None,
    max_hops: int = 2,
) -> dict:
    """对任务执行多跳先修根因诊断，返回可解释的根因假设、证据与学习计划。"""
    now = now or utcnow()
    units = {u.id: u for u in session.query(KnowledgeUnit).filter(KnowledgeUnit.course_id == course.id).all()}
    target = units.get(task.unit_id)
    if target is None:
        raise ValueError("知识单元不存在")
    states = get_states_view(session, course.user_id, course.id, now)
    dim = LEVEL_DIMENSION.get(task.level, "understand")
    dim_zh = DIMENSION_ZH.get(dim, dim)
    tasks_by_unit: Dict[int, List[CourseTask]] = {}
    for t in session.query(CourseTask).filter(CourseTask.course_id == course.id).order_by(CourseTask.order_index).all():
        tasks_by_unit.setdefault(t.unit_id, []).append(t)

    ancestors = _ancestors(units, target, max_hops=max_hops)
    root_causes: List[dict] = []
    for anc in ancestors:
        au: KnowledgeUnit = anc["unit"]
        hop = anc["hop"]
        st_map = states.get(au.id, {})
        probe_dim = dim
        st = st_map.get(dim)
        if (not st or int(st.get("evidence_count") or 0) == 0) and dim != "understand":
            for alt in ("understand", "apply", "analyze"):
                cand = st_map.get(alt)
                if cand and int(cand.get("evidence_count") or 0) > 0:
                    st = cand
                    probe_dim = alt
                    break
        evidence_count = int((st or {}).get("evidence_count") or 0)
        m = float((st or {}).get("mastery") or 0.0)
        m_upd = float((st or {}).get("mastery_at_update") or m)
        conf = float((st or {}).get("confidence") or 0.0)
        risk = float((st or {}).get("forgetting_risk") or 0.0)
        conflict = bool((st or {}).get("conflict"))
        nv = bool((st or {}).get("needs_verification"))
        probe_zh = DIMENSION_ZH.get(probe_dim, probe_dim)

        signals: List[str] = []
        severity = 0.0
        if evidence_count == 0 and not conflict and not nv:
            signals.append("missing_evidence")
            severity = 0.55
        else:
            if conflict:
                signals.append("conflict")
                severity = max(severity, 0.90)
            if nv:
                signals.append("needs_verification")
                severity = max(severity, 0.62)
            if m_upd < 0.35:
                signals.append("low_mastery")
                severity = max(severity, 0.95)
            elif m_upd < 0.65:
                signals.append("weak_mastery")
                severity = max(severity, 0.68)
            if risk >= 0.35 and m_upd >= 0.50:
                signals.append("forgetting_risk")
                severity = max(severity, 0.45)
        if not signals:
            continue  # 该先修状态良好，不作为根因候选
        label = _SIGNAL_ZH.get(signals[0], signals[0])
        score = round(severity * _HOP_WEIGHT.get(hop, 0.4), 4)
        # 为该先修单元寻找可执行的任务：优先相同探测维度，其次同单元任意任务
        cand_tasks = tasks_by_unit.get(au.id, [])
        probe_task = next((t for t in cand_tasks if LEVEL_DIMENSION.get(t.level) == probe_dim), None) or (cand_tasks[0] if cand_tasks else None)
        root_causes.append(
            {
                "unit_id": au.id,
                "unit_title": au.title,
                "hop": hop,
                "path": anc["path"],
                "score": score,
                "severity": severity,
                "signals": signals,
                "signal_zh": label,
                "probe_dimension": probe_dim,
                "probe_dimension_zh": probe_zh,
                "mastery": round(m, 4),
                "mastery_at_update": round(m_upd, 4),
                "confidence": round(conf, 4),
                "evidence_count": evidence_count,
                "conflict": conflict,
                "needs_verification": nv,
                "forgetting_risk": round(risk, 4),
                "hypothesis": _hypothesis_text(target.title, au.title, hop, label, m_upd, conf, evidence_count, probe_zh),
                "suggested_probe": f"针对先修「{au.title}」的「{probe_zh}」出诊断题（当前{label}，掌握度约 {m_upd:.0%}）",
                "suggested_task_id": probe_task.id if probe_task else None,
            }
        )
    root_causes.sort(key=lambda rc: (-rc["score"], rc["hop"], rc["unit_id"]))
    primary = root_causes[0] if root_causes else None

    plan_steps: List[str] = []
    if primary:
        plan_steps.append(f"① 先诊断：{primary['suggested_probe']}，区分是遗忘、误解还是从未学习。")
        plan_steps.append(
            f"② 若诊断确认薄弱：先学习/巩固「{primary['unit_title']}」（建议动作 "
            f"{'补救讲解 + 练习' if primary['mastery_at_update'] < 0.35 else '讲解/练习巩固'}），再重新评估。"
        )
        if len(root_causes) > 1:
            others = "、".join(f"「{rc['unit_title']}」" for rc in root_causes[1:3])
            plan_steps.append(f"③ 同时关注其他先修信号：{others}（见根因列表）。")
        plan_steps.append(f"{'④' if len(root_causes) > 1 else '③'} 先修达标后回到「{task.title}」继续练习，并观察掌握度与置信度是否稳定提升。")
    else:
        plan_steps.append("① 先修链未发现明显缺口：当前困难更可能来自本单元理解、题目难度或偶然失误。")
        plan_steps.append(f"② 建议在「{target.title}」内先做诊断性提问或更换一道题，确认是否为稳定误解，再决定补救或推进。")

    summary = (
        f"「{task.title}」的先修链共检查 {len(ancestors)} 个先修单元，发现 {len(root_causes)} 条根因假设；"
        f"首要假设为「{primary['unit_title']}」（{primary['signal_zh']}，路径 {' → '.join(primary['path'])}）。"
        if primary
        else f"「{task.title}」的先修链共检查 {len(ancestors)} 个先修单元，未发现明显先修缺口。"
    )
    llm_summary = _llm_summary(llm, target.title, task.title, root_causes)
    if llm_summary:
        summary = llm_summary

    return {
        "task_id": task.id,
        "task_title": task.title,
        "target_unit_id": target.id,
        "target_unit_title": target.title,
        "level": task.level,
        "dimension": dim,
        "dimension_zh": dim_zh,
        "max_hops": max_hops,
        "ancestors_checked": [
            {"unit_id": a["unit"].id, "unit_title": a["unit"].title, "hop": a["hop"], "path": a["path"]} for a in ancestors
        ],
        "root_causes": root_causes,
        "primary_hypothesis": primary,
        "summary": summary,
        "plan": plan_steps,
        "used_llm": bool(llm_summary),
        "evidence": [
            {
                "unit_id": rc["unit_id"], "unit_title": rc["unit_title"], "dimension": rc["probe_dimension"],
                "mastery": rc["mastery"], "mastery_at_update": rc["mastery_at_update"],
                "confidence": rc["confidence"], "evidence_count": rc["evidence_count"],
                "conflict": rc["conflict"], "needs_verification": rc["needs_verification"],
                "forgetting_risk": rc["forgetting_risk"], "signals": rc["signals"],
            }
            for rc in root_causes
        ],
        "generated_at": now.isoformat(),
    }
