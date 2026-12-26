"""通用评价器：按题目类型选择评分策略，统一输出学习证据。

可信程度说明：
  - 客观题/填空题/数值题：确定性程序判分，证据强度高；
  - 开放题：优先 LLM 评分细则评价，否则使用关键词/文本覆盖度的规则评分，证据强度较低；
  - 评价结果并不能直接等同于“真正掌握”，只是可追溯的证据。
"""
from __future__ import annotations

import re
from typing import Dict, List, Optional

from ..utils import clamp, nfkc, normalize_name, token_set


def _norm(text: str) -> str:
    return re.sub(r"\s+", "", nfkc(str(text or "").lower()))


def _strip_punct(text: str) -> str:
    return re.sub(r"[，。；：、,.!！?？;:\"'“”‘’（）()\[\]【】]", "", _norm(text))


def _make_result(
    score: float,
    result: str,
    evidence_strength: float,
    grading_method: str,
    grading_confidence: float,
    feedback: str,
    requires_review: bool = False,
    error_candidates: Optional[List[dict]] = None,
    rubric_breakdown: Optional[List[dict]] = None,
    extra: Optional[dict] = None,
) -> dict:
    out = {
        "score": round(clamp(score), 4),
        "result": result,
        "evidence_strength": round(clamp(evidence_strength), 4),
        "grading_method": grading_method,
        "grading_confidence": round(clamp(grading_confidence), 4),
        "requires_review": bool(requires_review),
        "feedback": feedback,
        "error_candidates": error_candidates or [],
        "rubric_breakdown": rubric_breakdown or [],
    }
    if extra:
        out.update(extra)
    return out


_OPTION_ERROR_TYPE_ZH = {
    "misconception": "落入了常见误区",
    "wrong_condition": "把适用条件/方向/性质说反",
    "concept_confusion": "与相邻概念或正确表述混淆",
    "irrelevant": "答非所问，没有回应题干",
}


def _label(score: float) -> str:
    if score >= 0.75:
        return "correct"
    if score >= 0.35:
        return "partial"
    return "incorrect"


def _eval_objective(assessment, response: str) -> dict:
    answer = assessment.answer or {}
    options = assessment.options or []
    correct_key = str(answer.get("key") or answer.get("answer") or "").strip().upper()
    raw = nfkc(str(response or "")).strip()
    chosen_key = ""
    m = re.match(r"^([A-Za-z])[\s.、:：)]*", raw)
    if m:
        chosen_key = m.group(1).upper()
    if not chosen_key:
        for opt in options:
            text = str(opt.get("text") if isinstance(opt, dict) else opt)
            if _strip_punct(raw) and (_strip_punct(raw) == _strip_punct(text) or _strip_punct(raw) in _strip_punct(text)):
                chosen_key = str(opt.get("key") if isinstance(opt, dict) else "").upper()
                break
    correct = bool(correct_key) and chosen_key == correct_key
    score = 1.0 if correct else 0.0
    wrong_text = ""
    chosen_error_type = ""
    chosen_error_label = ""
    for opt in options:
        if isinstance(opt, dict) and str(opt.get("key", "")).upper() == chosen_key:
            wrong_text = str(opt.get("text") or "")
            chosen_error_type = str(opt.get("error_type") or "").strip()
            chosen_error_label = _OPTION_ERROR_TYPE_ZH.get(chosen_error_type, "")
    feedback = "回答正确。" if correct else f"回答不正确，正确答案是 {correct_key}。"
    if not correct and chosen_error_label:
        feedback += f" 你选择的选项错在：{chosen_error_label}。"
    errors = []
    if not correct:
        desc = f"概念辨析错误：选择了“{wrong_text[:60]}”" if wrong_text else "未选择有效选项"
        if chosen_error_label:
            desc += f"（错因：{chosen_error_label}）"
        errors.append(
            {
                "type": chosen_error_type or "knowledge_gap_or_misconception",
                "unit_id": assessment.unit_id,
                "description": desc,
                "severity": "medium",
            }
        )
    return _make_result(
        score,
        "correct" if correct else "incorrect",
        evidence_strength=1.0,
        grading_method="deterministic_objective",
        grading_confidence=1.0,
        feedback=feedback,
        error_candidates=errors,
        extra={
            "chosen_key": chosen_key,
            "correct_key": correct_key,
            "chosen_error_type": chosen_error_type,
        },
    )


def _eval_fill_blank(assessment, response: str) -> dict:
    answer = assessment.answer or {}
    accepted = [str(x) for x in (answer.get("accepted") or [])]
    if answer.get("value"):
        accepted.append(str(answer["value"]))
    resp = _strip_punct(response)
    ok = any(_strip_punct(a) and (_strip_punct(a) == resp or _strip_punct(a) in resp) for a in accepted)
    score = 1.0 if ok else 0.0
    feedback = "填空正确。" if ok else f"填空不正确，参考答案：{accepted[0] if accepted else ''}。"
    errors = []
    if not ok:
        errors.append({"type": "recall_gap", "unit_id": assessment.unit_id, "description": "核心术语/答案未准确回忆", "severity": "low"})
    return _make_result(
        score,
        "correct" if ok else "incorrect",
        evidence_strength=0.9,
        grading_method="deterministic_fill_blank",
        grading_confidence=0.98,
        feedback=feedback,
        error_candidates=errors,
    )


def _extract_number(text: str) -> Optional[float]:
    m = re.search(r"[-+]?\d+(?:\.\d+)?", nfkc(str(text or "")).replace(",", ""))
    return float(m.group(0)) if m else None


def _eval_numeric(assessment, response: str) -> dict:
    answer = assessment.answer or {}
    target = _extract_number(str(answer.get("value", "")))
    got = _extract_number(str(response))
    tol = float(answer.get("tolerance") or max(0.01, abs(target or 0) * 0.01))
    # 加 1e-9 容差避免二进制浮点误差（如 |0.74 - 0.75| = 0.010000000000000009）
    ok = got is not None and target is not None and abs(got - target) <= tol + 1e-9
    score = 1.0 if ok else 0.0
    feedback = "数值计算正确。" if ok else f"数值不正确，参考答案：{answer.get('value')}（容差 {tol}）。"
    errors = []
    if not ok:
        errors.append({"type": "calculation_error", "unit_id": assessment.unit_id, "description": "数值或公式计算结果偏差", "severity": "medium"})
    return _make_result(
        score,
        "correct" if ok else "incorrect",
        evidence_strength=0.95,
        grading_method="deterministic_numeric",
        grading_confidence=0.98,
        feedback=feedback,
        error_candidates=errors,
    )


def _score_criterion_keywords(response: str, keywords: List[str]) -> float:
    resp = _norm(response)
    for kw in keywords or []:
        k = _norm(kw)
        if k and k in resp:
            return 1.0
    return 0.0


def _score_criterion_overlap(response: str, reference_text: str, threshold: float = 0.18) -> float:
    ref_tokens = token_set(reference_text or "")
    resp_tokens = token_set(response)
    if not ref_tokens or not resp_tokens:
        return 0.0
    coverage = len(ref_tokens & resp_tokens) / len(ref_tokens)
    if coverage >= threshold:
        return 1.0
    return round(0.5 * coverage / max(threshold, 1e-6), 4)


def _eval_rubric_keywords(assessment, response: str) -> dict:
    rubric = assessment.rubric or []
    if not rubric:
        # 无评分细则时退化为长度启发
        length_ok = len(_norm(response)) >= 20
        score = 0.6 if length_ok else 0.2
        return _make_result(
            score, _label(score), 0.45, "rubric_fallback_length", 0.4,
            "该题缺少评分细则，仅按回答完整性给出参考结果。", requires_review=True,
        )
    breakdown = []
    total_w = 0.0
    weighted = 0.0
    missing = []
    for crit in rubric:
        weight = float(crit.get("weight") or 0.0)
        ctype = crit.get("type") or "any_keyword"
        if ctype == "overlap":
            cscore = _score_criterion_overlap(response, str(crit.get("reference_text") or ""), float(crit.get("threshold") or 0.18))
        else:
            cscore = _score_criterion_keywords(response, crit.get("keywords") or [])
        total_w += weight
        weighted += weight * cscore
        met = cscore >= 0.75
        breakdown.append(
            {
                "id": crit.get("id"),
                "description": crit.get("description"),
                "weight": weight,
                "score": round(cscore, 4),
                "met": met,
            }
        )
        if not met:
            missing.append(crit.get("description") or crit.get("id") or "评分要点")
    score = weighted / total_w if total_w > 0 else 0.0
    result = _label(score)
    if len(_strip_punct(response)) < 8:
        score = min(score, 0.2)
        result = "incorrect"
    feedback = "回答覆盖了主要评分要点。" if result == "correct" else f"回答部分覆盖评分要点，未充分体现：{'；'.join(missing[:3])}。"
    errors = [
        {"type": "rubric_gap", "unit_id": assessment.unit_id, "description": f"未充分说明：{m}", "severity": "low"}
        for m in missing
    ]
    requires_review = result == "partial" or 0.5 <= score < 0.78
    return _make_result(
        score,
        result,
        evidence_strength=0.52,
        grading_method="rubric_keyword",
        grading_confidence=0.55,
        feedback=feedback,
        requires_review=requires_review,
        error_candidates=errors,
        rubric_breakdown=breakdown,
    )


def _eval_rubric_llm(assessment, response: str, llm) -> Optional[dict]:
    rubric = assessment.rubric or []
    system = (
        "你是严格的教学评价助手。请依据评分细则评价学生回答，只输出 JSON："
        '{"criteria":[{"id":"","score":0.0,"reason":""}],"overall":0.0,"feedback":""}。'
        "overall 为 0-1 加权总分。不要因为回答冗长而给高分，只依据评分要点。"
    )
    user = (
        f"题目：{assessment.prompt}\n评分细则：{rubric}\n学生回答：{response}\n"
        "请逐条给出 0-1 得分和简短理由。"
    )
    data = llm.chat_json(system, user, temperature=0.0)
    if not isinstance(data, dict) or not isinstance(data.get("criteria"), list):
        return None
    by_id = {str(c.get("id")): c for c in data["criteria"] if isinstance(c, dict)}
    total_w = 0.0
    weighted = 0.0
    breakdown = []
    missing = []
    for crit in rubric:
        cid = str(crit.get("id"))
        weight = float(crit.get("weight") or 0.0)
        raw = by_id.get(cid)
        if raw is None:
            return None
        try:
            cscore = clamp(float(raw.get("score", 0.0)))
        except Exception:
            return None
        total_w += weight
        weighted += weight * cscore
        met = cscore >= 0.75
        breakdown.append(
            {
                "id": cid,
                "description": crit.get("description"),
                "weight": weight,
                "score": round(cscore, 4),
                "met": met,
                "reason": str(raw.get("reason") or "")[:200],
            }
        )
        if not met:
            missing.append(crit.get("description") or cid)
    if total_w <= 0:
        return None
    score = clamp(weighted / total_w)
    result = _label(score)
    errors = [
        {"type": "rubric_gap", "unit_id": assessment.unit_id, "description": f"未充分说明：{m}", "severity": "low"}
        for m in missing
    ]
    return _make_result(
        score,
        result,
        evidence_strength=0.60,
        grading_method="rubric_llm",
        grading_confidence=0.78,
        feedback=str(data.get("feedback") or "").strip() or ("回答覆盖了主要评分要点。" if result == "correct" else "回答还有待完善。"),
        requires_review=False,
        error_candidates=errors,
        rubric_breakdown=breakdown,
    )


def evaluate_assessment(assessment, response, llm=None) -> dict:
    """根据题目 evaluator_type 评价学生作答，返回统一结构。"""
    qtype = (assessment.question_type or "").lower()
    evaluator = (assessment.evaluator_type or "").lower()
    response_text = response if isinstance(response, str) else str(response)

    if qtype in {"single_choice", "true_false", "multi_choice"} or evaluator == "objective":
        result = _eval_objective(assessment, response_text)
    elif qtype in {"fill_blank", "short_blank"} or evaluator == "fill_blank":
        result = _eval_fill_blank(assessment, response_text)
    elif qtype == "numeric" or evaluator == "numeric":
        result = _eval_numeric(assessment, response_text)
    else:
        result = None
        if llm is not None and getattr(llm, "enabled", False) and (assessment.rubric or []):
            try:
                result = _eval_rubric_llm(assessment, response_text, llm)
            except Exception:
                result = None
        if result is None:
            result = _eval_rubric_keywords(assessment, response_text)

    # 统一生成知识证据
    meta = assessment.meta or {}
    dimension = meta.get("dimension") or "understand"
    evidence = [
        {
            "unit_id": assessment.unit_id,
            "dimension": dimension,
            "result": result["result"],
            "score": result["score"],
            "evidence_strength": result["evidence_strength"],
        }
    ]
    result["knowledge_evidence"] = evidence
    return result
