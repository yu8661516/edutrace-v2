"""评测指标计算：纯函数，便于单测与复用。"""
from __future__ import annotations

import math
from typing import Iterable, List, Sequence


def safe_div(numerator: float, denominator: float, default: float = 0.0) -> float:
    return float(numerator) / float(denominator) if denominator else default


def prf(tp: int, fp: int, fn: int) -> dict:
    """由 TP/FP/FN 计算 precision / recall / F1（分母为 0 时返回 0）。"""
    precision = safe_div(tp, tp + fp)
    recall = safe_div(tp, tp + fn)
    f1 = safe_div(2 * precision * recall, precision + recall)
    return {
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1": round(f1, 4),
    }


def mean(values: Iterable[float], default: float = 0.0) -> float:
    vals = [float(v) for v in values]
    return sum(vals) / len(vals) if vals else default


def mae(preds: Sequence[float], targets: Sequence[float]) -> float:
    pairs = [(float(p), float(t)) for p, t in zip(preds, targets)]
    return mean((abs(p - t) for p, t in pairs), 0.0)


def rmse(preds: Sequence[float], targets: Sequence[float]) -> float:
    pairs = [(float(p), float(t)) for p, t in zip(preds, targets)]
    if not pairs:
        return 0.0
    return math.sqrt(sum((p - t) ** 2 for p, t in pairs) / len(pairs))


def binary_metrics(preds: Sequence[bool], labels: Sequence[bool]) -> dict:
    """二分类（正类=已掌握）的 accuracy / precision / recall / F1。"""
    tp = sum(1 for p, y in zip(preds, labels) if p and y)
    fp = sum(1 for p, y in zip(preds, labels) if p and not y)
    fn = sum(1 for p, y in zip(preds, labels) if not p and y)
    tn = sum(1 for p, y in zip(preds, labels) if not p and not y)
    out = prf(tp, fp, fn)
    out["accuracy"] = round(safe_div(tp + tn, len(preds)), 4)
    out["tn"] = tn
    return out


def round_list(values: Sequence[float], digits: int = 4) -> List[float]:
    return [round(float(v), digits) for v in values]
