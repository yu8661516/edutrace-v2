"""从融合后的领域知识图谱构建“可学习知识单元”。

区分：
  - 领域知识实体（节点，可以很细）
  - 可学习知识单元（有学习目标、先修、难度、预计时长与评价方式的教学对象）

只有章节级主概念作为学习单元，公式/误区/案例等细分实体作为单元内知识引用，
避免“每个抽取到的实体都变成一节课”。
"""
from __future__ import annotations

from typing import Dict, List, Set

from sqlalchemy.orm import Session

from ..models import KnowledgeEdge, KnowledgeNode, KnowledgeSource, KnowledgeUnit
from ..utils import dedupe_keep_order, normalize_name, shorten

_APPLICATION_TYPES = {"Method", "Formula", "Principle", "Proposition"}
_ANALYSIS_TYPES = {"Misconception", "Proposition", "Principle"}


def _build_objectives(title: str, detail_types: Set[str], detail_names: List[str]) -> List[str]:
    objs = [f"能够准确解释「{title}」的核心含义"]
    if detail_types & {"Method", "Formula"}:
        objs.append(f"能够在典型问题中正确运用「{title}」相关方法或公式")
    if detail_types & {"Principle", "Proposition"}:
        objs.append(f"能够说明「{title}」相关原理/结论成立的条件与适用范围")
    if "Misconception" in detail_types:
        objs.append(f"能够识别并避免关于「{title}」的常见误区")
    if "Example" in detail_types or len(objs) < 2:
        example_names = [n for n in detail_names]
        objs.append(f"能够结合具体实例说明「{title}」的应用方式")
    if len(objs) < 2:
        objs.append(f"能够用自己的话复述「{title}」并说明其与相关知识的关系")
    # 去重并限制 4 条
    return dedupe_keep_order(objs)[:4]


def build_units(session: Session, course_id: int) -> List[KnowledgeUnit]:
    nodes = session.query(KnowledgeNode).filter(KnowledgeNode.course_id == course_id).order_by(KnowledgeNode.id).all()
    edges = session.query(KnowledgeEdge).filter(KnowledgeEdge.course_id == course_id).all()
    sources = session.query(KnowledgeSource).filter(KnowledgeSource.course_id == course_id).all()
    node_by_id = {n.id: n for n in nodes}
    src_by_node: Dict[int, List[KnowledgeSource]] = {}
    for s in sources:
        src_by_node.setdefault(s.node_id, []).append(s)

    unit_nodes = [n for n in nodes if n.is_learning_unit]
    if not unit_nodes:
        return []
    unit_node_ids = {n.id for n in unit_nodes}

    # 别名索引（用于将 LLM 给出的 unit_name 解析为节点）
    name_index: Dict[str, KnowledgeNode] = {}
    for n in nodes:
        for key in [n.name] + list(n.aliases or []):
            nk = normalize_name(key)
            if nk and nk not in name_index:
                name_index[nk] = n

    # 细节节点归属单元
    owner: Dict[int, int] = {}
    for e in edges:
        if e.relation_type == "part_of" and e.target_id in unit_node_ids:
            src = node_by_id.get(e.source_id)
            if src and src.id != e.target_id:
                owner.setdefault(src.id, e.target_id)
    for n in nodes:
        if n.id in unit_node_ids or n.id in owner:
            continue
        uname = (n.meta or {}).get("unit_name")
        if uname:
            cand = name_index.get(normalize_name(uname))
            if cand and cand.id in unit_node_ids:
                owner[n.id] = cand.id

    # 单元级先修关系
    prereq_map: Dict[int, List[int]] = {u.id: [] for u in unit_nodes}
    prereq_weights: Dict[int, Dict[int, float]] = {u.id: {} for u in unit_nodes}
    for e in edges:
        if e.relation_type != "prerequisite":
            continue
        s_unit = e.source_id if e.source_id in unit_node_ids else owner.get(e.source_id)
        t_unit = e.target_id if e.target_id in unit_node_ids else owner.get(e.target_id)
        if s_unit is None or t_unit is None or s_unit == t_unit:
            continue
        if t_unit not in prereq_map.get(s_unit, []):
            prereq_map[s_unit].append(t_unit)
        prereq_weights[s_unit][t_unit] = max(float(e.weight or 0.0), prereq_weights[s_unit].get(t_unit, 0.0))

    created: List[KnowledgeUnit] = []
    unit_id_by_node: Dict[int, int] = {}
    for node in unit_nodes:
        details = [n for n in nodes if owner.get(n.id) == node.id and n.id != node.id]
        detail_types = {d.node_type for d in details}
        detail_names = [d.name for d in details]
        objectives = _build_objectives(node.name, detail_types, detail_names)
        capabilities = ["conceptual_understanding"]
        if detail_types & _APPLICATION_TYPES or node.node_type in _APPLICATION_TYPES:
            capabilities.append("application")
        if detail_types & _ANALYSIS_TYPES or len(details) >= 3:
            capabilities.append("analysis")

        pre_node_ids = dedupe_keep_order([int(p) for p in prereq_map.get(node.id, [])])
        difficulty = 2
        if len(details) >= 2:
            difficulty += 1
        if detail_types & _APPLICATION_TYPES or node.node_type in _APPLICATION_TYPES:
            difficulty += 1
        if len(pre_node_ids) >= 2:
            difficulty += 1
        difficulty = max(1, min(5, difficulty))
        est = 12 + 3 * len(details) + 4 * (difficulty - 1)
        est = max(15, min(55, int(round(est / 5.0) * 5)))

        # 来源引用
        source_refs: List[dict] = []
        seen_refs = set()
        for n in [node] + details:
            for s in src_by_node.get(n.id, []):
                key = (s.document_id, s.chunk_id, s.page, shorten(s.quote, 40))
                if key in seen_refs:
                    continue
                seen_refs.add(key)
                source_refs.append(
                    {
                        "document_id": s.document_id,
                        "chunk_id": s.chunk_id,
                        "page": s.page,
                        "quote": shorten(s.quote, 240),
                        "node_id": n.id,
                        "node_name": n.name,
                        "expression": shorten(s.expression, 200),
                    }
                )
        source_refs = source_refs[:16]

        unit = KnowledgeUnit(
            course_id=course_id,
            node_id=node.id,
            title=node.name,
            canonical_name=node.canonical_name,
            aliases=list(node.aliases or []),
            description=node.description or "",
            knowledge_refs=[node.id] + [d.id for d in details],
            learning_objectives=objectives,
            prerequisite_unit_ids=[],  # 第二遍回填为 KnowledgeUnit.id
            difficulty=difficulty,
            estimated_minutes=est,
            source_refs=source_refs,
            assessment_capabilities=capabilities,
            meta={
                "node_type": node.node_type,
                "detail_types": sorted(detail_types),
                "detail_names": detail_names,
                "expressions": (node.meta or {}).get("expressions", []),
            },
        )
        session.add(unit)
        session.flush()
        created.append(unit)
        unit_id_by_node[node.id] = unit.id
        # 标注节点所属单元
        meta = dict(node.meta or {})
        meta["unit_id"] = unit.id
        node.meta = meta
        for d in details:
            dmeta = dict(d.meta or {})
            dmeta["unit_id"] = unit.id
            d.meta = dmeta

    # 第二遍：把先修关系的“节点 id”解析为“单元 id”
    for unit in created:
        node_id = next(nid for nid, uid in unit_id_by_node.items() if uid == unit.id)
        pre_unit_ids: List[int] = []
        weight_by_unit: Dict[str, float] = {}
        for p_node in prereq_map.get(node_id, []):
            p_unit = unit_id_by_node.get(p_node)
            if p_unit is None or p_unit == unit.id:
                continue
            if p_unit not in pre_unit_ids:
                pre_unit_ids.append(p_unit)
            weight_by_unit[str(p_unit)] = round(float(prereq_weights[node_id].get(p_node, 1.0)), 4)
        unit.prerequisite_unit_ids = pre_unit_ids
        meta = dict(unit.meta or {})
        meta["prereq_weights"] = weight_by_unit
        unit.meta = meta

    session.flush()
    return created
