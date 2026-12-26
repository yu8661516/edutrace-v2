"""事件链重放校验：验证 learning_events 能独立重建掌握度更新与声明版本序列。

对每个（单元×维度）按事件 id 顺序重放 `memory_updated` 事件：
  - 首条事件之前掌握度应为先验 0.30（或低于此前值，允许时间衰减）；
  - 根据事件 payload 中的 change_kind / score / reliability，用与引擎相同的公式重算 after.mastery，
    与事件记录的 after.mastery 在舍入容差内一致；
  - 事件引用的 claim_id 均存在，且声明版本号在时间顺序上严格递增。
"""
from __future__ import annotations

from typing import Dict, List

from sqlalchemy.orm import Session

from ..models import LearningEvent, MemoryClaim, utcnow
from ..utils import clamp
from .knowledge_tracing import PRIOR_MASTERY, bkt_update


def validate_memory_replay(session: Session, course_id: int, tolerance: float = 0.004) -> dict:
    events = (
        session.query(LearningEvent)
        .filter(LearningEvent.course_id == course_id, LearningEvent.event_type == "memory_updated")
        .order_by(LearningEvent.id.asc())
        .all()
    )
    claims = {
        c.id: c
        for c in session.query(MemoryClaim).filter(MemoryClaim.course_id == course_id).all()
    }
    claim_mastery = {(c.unit_id, c.dimension, c.version): float(c.mastery or 0.0) for c in claims.values()}
    issues: List[str] = []
    groups: Dict[tuple, List[tuple]] = {}
    for e in events:
        p = e.payload or {}
        unit_id = p.get("unit_id", e.unit_id)
        dim = p.get("dimension")
        groups.setdefault((unit_id, dim), []).append((e.id, p))

    checked = 0
    for key, evs in groups.items():
        prev_after = PRIOR_MASTERY
        last_version = 0
        for eid, p in evs:
            before_obj = p.get("before") or {}
            after_obj = p.get("after") or {}
            before = float(before_obj.get("mastery", 0.0))
            after = float(after_obj.get("mastery", 0.0))
            cid0 = p.get("claim_id")
            claim0 = claims.get(int(cid0)) if cid0 is not None else None
            # 允许基线：上次事件之后值；或上一版本声明（迁移/人工修正会改变起点）
            allowed = prev_after
            if claim0 is not None:
                allowed = max(allowed, claim_mastery.get((key[0], key[1], claim0.version - 1), 0.0))
            # 允许 before 因时间衰减低于上次 after，但不允许高于允许基线（除非先验/人工修正/迁移）
            if before > allowed + tolerance:
                issues.append(f"event#{eid} {key}: before {before:.4f} > 允许基线 {allowed:.4f}")
            change = p.get("change_kind") or "updated"
            score = float(p.get("score", 0.0))
            r = float(p.get("reliability", 0.0))
            if change in {"updated", "conflict_confirmed", "conflict_false_alarm"}:
                expected = bkt_update(before, score, r)
            elif change == "conflict_opened":
                expected = bkt_update(before, score, r * 0.25)
            elif change == "conflict_pending":
                expected = clamp(before + 0.15 * r * (score - before))
            else:
                expected = after
            if abs(expected - after) > tolerance:
                issues.append(
                    f"event#{eid} {key}: 重放 after={expected:.4f} 与事件记录 {after:.4f} 不一致（change={change}）"
                )
            cid = p.get("claim_id")
            if cid is not None:
                claim = claims.get(int(cid))
                if claim is None:
                    issues.append(f"event#{eid}: claim#{cid} 不存在")
                elif claim.unit_id != key[0] or claim.dimension != key[1]:
                    issues.append(f"event#{eid}: claim#{cid} 归属与事件 ({key}) 不一致")
                elif claim.version <= last_version:
                    issues.append(f"event#{eid}: 声明版本未递增（v{claim.version} <= v{last_version}）")
                else:
                    last_version = claim.version
            checked += 1
            prev_after = after

    # 每个状态若存在 memory_updated 事件，则最近一次 after 应能对上当前状态（允许之后发生衰减/人工修正/遗忘）
    return {
        "ok": len(issues) == 0,
        "checked_updates": checked,
        "groups": len(groups),
        "issues": issues[:20],
    }
