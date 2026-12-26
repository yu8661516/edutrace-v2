"""证据加权的轻量知识追踪（BKT 变体）。

每条学习证据表示为 (知识单元, 能力维度, 作答得分, 证据权重)。
使用贝叶斯似然比更新掌握度后验，并按证据可靠性幂次调节更新幅度；
再用一个小的学习转移项体现“每次练习都可能带来学习收益”。
"""
from __future__ import annotations

from ..utils import clamp

PRIOR_MASTERY = 0.30
SLIP = 0.10
GUESS = 0.20
LEARN_RATE = 0.05


def likelihood_ratio(score: float) -> float:
    s = clamp(score)
    p_obs_given_mastered = (1.0 - SLIP) * s + SLIP * (1.0 - s)
    p_obs_given_unmastered = GUESS * s + (1.0 - GUESS) * (1.0 - s)
    return max(1e-6, p_obs_given_mastered / p_obs_given_unmastered)


def bkt_update(mastery: float, score: float, reliability: float) -> float:
    m = clamp(mastery if mastery is not None else PRIOR_MASTERY, 0.02, 0.98)
    r = max(0.05, min(1.0, reliability))
    odds = m / (1.0 - m)
    lr = likelihood_ratio(score) ** r
    posterior = (odds * lr) / (1.0 + odds * lr)
    # 学习转移：向掌握方向的小幅移动
    post = posterior + (1.0 - posterior) * LEARN_RATE * r
    return clamp(post)


def update_confidence(confidence: float, reliability: float, evidence_strength: float = 1.0) -> float:
    c = clamp(confidence or 0.0)
    r = clamp(reliability)
    return clamp(c + (0.25 * r + 0.02 * clamp(evidence_strength)) * (1.0 - c))


def reliability_of(evidence: dict) -> float:
    strength = float(evidence.get("evidence_strength") or 0.5)
    # grading_confidence 由调用方注入，缺省视为 1
    gc = float(evidence.get("grading_confidence", 1.0) or 0.0)
    return clamp(strength * gc)
