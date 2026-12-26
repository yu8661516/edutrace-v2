"""多教材知识融合（实体对齐 + 关系合并 + 证据保留）。

四阶段融合：
  1) 候选实体召回：名称/别名精确匹配 + 相似度评分；
  2) 局部语境比较：定义、类型；
  3) 结构/关系信号（作为评分项，可选）；
  4) LLM 语义判别（可用时）与融合决策。

融合的是“知识身份”，不同教材的解释、案例与适用条件作为 expressions 保留。
"""
from __future__ import annotations

from typing import Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from ..models import Document, DocumentChunk, KnowledgeEdge, KnowledgeNode, KnowledgeSource
from ..utils import (
    cosine,
    dedupe_keep_order,
    hashed_embedding,
    jaccard,
    name_similarity,
    normalize_name,
    shorten,
    token_set,
)
from .ontology import normalize_node_type, normalize_relation_type

# 融合打分权重
ALPHA_SEMANTIC = 0.35
BETA_NAME = 0.35
GAMMA_TYPE = 0.15
DELTA_RELATION = 0.15
MERGE_THRESHOLD = 0.86
CANDIDATE_THRESHOLD = 0.70

_TYPE_COMPAT = {
    ("Concept", "Concept"): 1.0,
    ("Concept", "Principle"): 0.55,
    ("Concept", "Proposition"): 0.55,
    ("Concept", "Method"): 0.6,
    ("Method", "Formula"): 0.6,
    ("Principle", "Proposition"): 0.75,
}


def _type_compat(a: str, b: str) -> float:
    if a == b:
        return 1.0
    return _TYPE_COMPAT.get((a, b)) or _TYPE_COMPAT.get((b, a)) or 0.25


def _node_text(node: KnowledgeNode) -> str:
    exprs = []
    for e in (node.meta or {}).get("expressions", []) or []:
        if e.get("description"):
            exprs.append(e["description"])
    return " ".join([node.name, " ".join(node.aliases or []), node.description or ""] + exprs[:3])


def _entity_text(ent: dict) -> str:
    return " ".join([ent.get("name", ""), " ".join(ent.get("aliases") or []), ent.get("description", "")])


def fusion_score(a_name: str, a_aliases: list, a_type: str, a_text: str, node: KnowledgeNode) -> Dict[str, float]:
    b_names = [node.name] + list(node.aliases or [])
    name_sim = max([name_similarity(a_name, n) for n in b_names] + [0.0])
    # 别名交叉匹配
    for al in a_aliases or []:
        name_sim = max(name_sim, max([name_similarity(al, n) for n in b_names] + [0.0]))
    semantic = max(0.0, cosine(hashed_embedding(a_text), hashed_embedding(_node_text(node))))
    t_sim = _type_compat(a_type, node.node_type)
    # 关系结构信号：当前阶段以中性值近似，后续可由共同邻居覆盖
    rel_sim = 0.5
    score = ALPHA_SEMANTIC * semantic + BETA_NAME * name_sim + GAMMA_TYPE * t_sim + DELTA_RELATION * rel_sim
    return {"name": round(name_sim, 4), "semantic": round(semantic, 4), "type": round(t_sim, 4), "relation": rel_sim, "score": round(score, 4)}


def _llm_judge_merge(llm, ent: dict, node: KnowledgeNode) -> Optional[bool]:
    if llm is None or not getattr(llm, "enabled", False):
        return None
    system = (
        "你是知识图谱实体对齐判别器。判断两个来自不同教材的知识实体是否表达同一个知识身份（同一知识对象/概念）。\n"
        "只输出 JSON：{\"relation\":\"equivalent|contains|related|distinct\",\"confidence\":0-1}。\n"
        "判定规则：\n"
        "1) equivalent：名称可以不同（同义、缩写、跨语言翻译），但两者的 description 指向同一个知识对象/概念，互换后含义不变；confidence 需≥0.75。\n"
        "2) distinct：名称相同但 description 指向不同知识对象（同名异义），或两个互不相同的知识对象。\n"
        "3) contains：一个是另一个的下位概念、特例或组成部分（如：二叉树与二叉搜索树；弹性与需求价格弹性）。\n"
        "4) related：主题相关但不等价（如：栈与调用栈；进程与线程）。\n"
        "注意：不要因为名称相同就判 equivalent，必须以 description 的含义为准；也不要因为主题相近就判 equivalent。"
    )
    user = (
        f"实体A：name={ent.get('name')}; aliases={ent.get('aliases')}; type={ent.get('node_type')}; "
        f"description={ent.get('description')}\n"
        f"实体B：name={node.name}; aliases={node.aliases}; type={node.node_type}; description={node.description}"
    )
    data = llm.chat_json(system, user, temperature=0.0)
    if not isinstance(data, dict):
        return None
    rel = str(data.get("relation") or "").lower()
    conf = float(data.get("confidence") or 0.0)
    if rel == "equivalent" and conf >= 0.75:
        return True
    if rel in {"distinct", "related", "contains"}:
        return False
    return None


def _find_chunk(chunks: List[DocumentChunk], section: str, quote: str, page: int) -> Optional[DocumentChunk]:
    q = (quote or "").strip()
    if q:
        for ch in chunks:
            if q[:40] and q[:40] in (ch.text or ""):
                return ch
        for ch in chunks:
            if q[:20] and q[:20] in (ch.text or ""):
                return ch
    sec = normalize_name(section or "")
    if sec:
        for ch in chunks:
            if sec and (sec in normalize_name(ch.section) or normalize_name(ch.section) in sec):
                return ch
    for ch in chunks:
        if ch.page_start <= page <= ch.page_end:
            return ch
    return chunks[0] if chunks else None


def fuse_document_graph(
    session: Session,
    course_id: int,
    document: Document,
    chunks: List[DocumentChunk],
    extracted: dict,
    llm=None,
    *,
    allow_merge: bool = True,
    allow_alias: bool = True,
    allow_fuzzy: bool = True,
    allow_llm: bool = True,
    trace: Optional[List[dict]] = None,
) -> dict:
    """把一个文档抽取出的实体与关系融合进课程知识图谱。

    默认启用全部融合能力；评测消融时可关闭：
      - allow_merge=False             : 完全不做跨文档合并（B0 关键词基线）
      - allow_alias=False, allow_fuzzy=False : 仅按规范名精确匹配合并（B1 无别名基线）
      - allow_llm=False               : 仅使用规则融合（B2 无 LLM 消融）
    trace 若提供，将记录每个输入实体最终落到的节点 id（供评测对齐使用）。
    """
    existing_nodes = (
        session.query(KnowledgeNode).filter(KnowledgeNode.course_id == course_id).order_by(KnowledgeNode.id).all()
    )
    alias_index: Dict[str, KnowledgeNode] = {}

    def index_node(node: KnowledgeNode) -> None:
        for key in [node.name] + list(node.aliases or []):
            nk = normalize_name(key)
            if nk and nk not in alias_index:
                alias_index[nk] = node

    for n in existing_nodes:
        index_node(n)

    stats = {
        "document_id": document.id,
        "document_title": document.title,
        "extraction_mode": extracted.get("mode", "heuristic"),
        "input_entities": len(extracted.get("entities", [])),
        "input_relations": len(extracted.get("relations", [])),
        "new_nodes": 0,
        "merged_nodes": 0,
        "aliases_merged": 0,
        "expressions_preserved": 0,
        "relations_added": 0,
        "relations_merged": 0,
        "unresolved_relations": [],
        "derived_units": 0,
        "details": 0,
        "fuzzy_candidates": [],
        "llm_calls": 0,
        "llm_merges": 0,
        "llm_rejects": 0,
        "llm_alias_checks": 0,
    }
    expression_map: Dict[int, List[dict]] = {}

    for ent in extracted.get("entities", []):
        name = (ent.get("name") or "").strip()
        if not name:
            continue
        aliases = dedupe_keep_order([a.strip() for a in (ent.get("aliases") or []) if isinstance(a, str) and a.strip()])
        node_type = normalize_node_type(ent.get("node_type") or "Concept")
        desc = (ent.get("description") or "").strip()
        quote = (ent.get("source_quote") or desc or name).strip()
        page = int(ent.get("page") or 1)
        section = ent.get("section") or ""
        is_unit = bool(ent.get("is_learning_unit"))
        chunk = _find_chunk(chunks, section, quote, page)

        # 1) 名称/别名精确匹配
        candidate: Optional[KnowledgeNode] = None
        if allow_merge:
            match_keys = [name] + aliases if allow_alias else [name]
            for key in match_keys:
                nk = normalize_name(key)
                if nk and nk in alias_index:
                    cand = alias_index[nk]
                    # 粒度保护：学习单元（章节级）只与学习单元对齐，细粒度实体只与细粒度实体对齐，
                    # 防止“单元标题恰好等于某个概念”时把细节节点误提升为学习单元
                    if bool(cand.is_learning_unit) != bool(is_unit):
                        continue
                    candidate = cand
                    break
        decision_reason = "alias_exact" if candidate is not None else ""
        score_info: Dict[str, float] = {}
        a_text = _entity_text({**ent, "node_type": node_type})
        rejected_by_llm: Optional[KnowledgeNode] = None

        # 1b) 名称/别名精确命中但描述语义或类型差异较大：开启 LLM 时做“同名异义”核验
        if candidate is not None and allow_llm and llm is not None and getattr(llm, "enabled", False):
            sem = max(0.0, cosine(hashed_embedding(a_text), hashed_embedding(_node_text(candidate))))
            t_sim = _type_compat(node_type, candidate.node_type)
            if sem < 0.15 or t_sim < 0.8:
                stats["llm_calls"] += 1
                stats["llm_alias_checks"] += 1
                judged = _llm_judge_merge(llm, {**ent, "node_type": node_type}, candidate)
                if judged is False:
                    stats["llm_rejects"] += 1
                    rejected_by_llm = candidate
                    candidate = None
                    decision_reason = "llm_distinct"
                elif judged is True:
                    stats["llm_merges"] += 1
                    decision_reason = "alias_exact_llm_verified"

        # 2) 候选评分 + LLM 判别
        if candidate is None and existing_nodes and allow_merge and allow_fuzzy:
            best = None
            best_score = 0.0
            for node in existing_nodes:
                if node is rejected_by_llm or bool(node.is_learning_unit) != bool(is_unit):
                    continue
                info = fusion_score(name, aliases, node_type, a_text, node)
                if info["score"] > best_score:
                    best, best_score, score_info = node, info["score"], info
            if best is not None and best_score >= CANDIDATE_THRESHOLD:
                stats["fuzzy_candidates"].append(
                    {"name": name, "candidate": best.name, **score_info}
                )
                merge_ok = False
                if best_score >= 0.90 and score_info.get("name", 0) >= 0.90 and _type_compat(node_type, best.node_type) >= 0.8:
                    merge_ok = True
                    decision_reason = "high_score"
                else:
                    judged = None
                    if allow_llm and llm is not None and getattr(llm, "enabled", False):
                        stats["llm_calls"] += 1
                        judged = _llm_judge_merge(llm, {**ent, "node_type": node_type}, best)
                    if judged is True:
                        merge_ok = True
                        stats["llm_merges"] += 1
                        decision_reason = "llm_equivalent"
                    elif judged is False:
                        stats["llm_rejects"] += 1
                        decision_reason = "llm_distinct"
                if merge_ok:
                    candidate = best
            # 仅保留少量候选记录，避免元数据膨胀
            if len(stats["fuzzy_candidates"]) > 20:
                stats["fuzzy_candidates"] = stats["fuzzy_candidates"][:20]

        expression = {
            "document_id": document.id,
            "document_title": document.title,
            "description": desc,
            "page": page,
            "chunk_id": chunk.id if chunk else None,
            "quote": shorten(quote, 300),
        }

        if candidate is not None:
            node = candidate
            stats["merged_nodes"] += 1
            old_aliases = list(node.aliases or [])
            new_aliases = dedupe_keep_order(
                old_aliases + aliases + ([name] if normalize_name(name) != normalize_name(node.name) else [])
            )
            stats["aliases_merged"] += max(0, len(new_aliases) - len(old_aliases))
            node.aliases = new_aliases
            expressions = expression_map.get(node.id)
            if expressions is None:
                expressions = list((node.meta or {}).get("expressions", []) or [])
            expressions.append(expression)
            expression_map[node.id] = expressions
            meta = dict(node.meta or {})
            meta["expressions"] = expressions
            meta["merged_from"] = dedupe_keep_order(list(meta.get("merged_from", [])) + [document.title])
            node.meta = meta
            stats["expressions_preserved"] += 1
            if desc and len(desc) > len(node.description or ""):
                node.description = desc
            if is_unit:
                node.is_learning_unit = True
            node.node_type = normalize_node_type(node.node_type)
            # 更新别名索引
            index_node(node)
        else:
            node = KnowledgeNode(
                course_id=course_id,
                name=name,
                canonical_name=normalize_name(name),
                node_type=node_type,
                description=desc,
                aliases=aliases,
                difficulty=int(ent.get("difficulty") or 2),
                confidence=0.85 if extracted.get("mode") == "llm" else 0.7,
                is_learning_unit=is_unit,
                meta={
                    "role": ent.get("role", "unit" if is_unit else "detail"),
                    "expressions": [expression],
                    "merged_from": [document.title],
                    "source_sections": [section] if section else [],
                    "decision_reason": decision_reason or "new",
                    "unit_name": ent.get("unit_name") or "",
                },
            )
            session.add(node)
            session.flush()
            existing_nodes.append(node)
            expression_map[node.id] = [expression]
            index_node(node)
            stats["new_nodes"] += 1
            if is_unit:
                stats["derived_units"] += 1
            else:
                stats["details"] += 1

        if trace is not None:
            trace.append(
                {
                    "document_id": document.id,
                    "document_title": document.title,
                    "name": name,
                    "aliases": aliases,
                    "is_learning_unit": is_unit,
                    "node_id": node.id,
                    "merged": candidate is not None,
                }
            )

        # 每一条来源都保留
        source = KnowledgeSource(
            course_id=course_id,
            node_id=node.id,
            document_id=document.id,
            chunk_id=chunk.id if chunk else None,
            page=page,
            quote=shorten(quote, 500),
            expression=desc,
        )
        session.add(source)

    # 关系合并
    edge_cache: Dict[Tuple[int, int, str], KnowledgeEdge] = {}
    for edge in session.query(KnowledgeEdge).filter(KnowledgeEdge.course_id == course_id).all():
        edge_cache[(edge.source_id, edge.target_id, edge.relation_type)] = edge

    def resolve(name: str) -> Optional[KnowledgeNode]:
        if not name:
            return None
        nk = normalize_name(name)
        if nk in alias_index:
            return alias_index[nk]
        # 去掉常见后缀再试一次
        for suffix in ("算法", "方法", "技术"):
            if nk.endswith(suffix) and nk[: -len(suffix)] in alias_index:
                return alias_index[nk[: -len(suffix)]]
        best, best_sim = None, 0.0
        for key, node in alias_index.items():
            sim = name_similarity(nk, key)
            if sim > best_sim:
                best, best_sim = node, sim
        if best is not None and best_sim >= 0.9:
            return best
        return None

    for rel in extracted.get("relations", []):
        s_name, t_name = rel.get("source"), rel.get("target")
        s_node, t_node = resolve(s_name), resolve(t_name)
        if s_node is None or t_node is None or s_node.id == t_node.id:
            stats["unresolved_relations"].append({"source": s_name, "target": t_name, "type": rel.get("type")})
            continue
        rtype = normalize_relation_type(rel.get("type") or "related_to")
        weight = float(rel.get("weight") or 1.0)
        evidence = {
            "document_id": document.id,
            "document_title": document.title,
            "evidence": rel.get("evidence") or "",
        }
        key = (s_node.id, t_node.id, rtype)
        if key in edge_cache:
            edge = edge_cache[key]
            edge.weight = max(float(edge.weight or 0.0), weight)
            ev = list(edge.evidence or [])
            if len(ev) < 8:
                ev.append(evidence)
            edge.evidence = ev
            stats["relations_merged"] += 1
        else:
            edge = KnowledgeEdge(
                course_id=course_id,
                source_id=s_node.id,
                target_id=t_node.id,
                relation_type=rtype,
                weight=weight,
                evidence=[evidence],
            )
            session.add(edge)
            edge_cache[key] = edge
            stats["relations_added"] += 1

    session.flush()
    # 汇总最终统计
    stats["total_nodes"] = session.query(KnowledgeNode).filter(KnowledgeNode.course_id == course_id).count()
    stats["total_edges"] = session.query(KnowledgeEdge).filter(KnowledgeEdge.course_id == course_id).count()
    stats["unresolved_relations"] = stats["unresolved_relations"][:20]
    stats["fuzzy_candidates"] = stats["fuzzy_candidates"][:10]
    stats["expressions_preserved"] = stats["expressions_preserved"] or stats["merged_nodes"]
    return stats


def get_graph(session: Session, course_id: int) -> dict:
    nodes = session.query(KnowledgeNode).filter(KnowledgeNode.course_id == course_id).order_by(KnowledgeNode.id).all()
    edges = session.query(KnowledgeEdge).filter(KnowledgeEdge.course_id == course_id).order_by(KnowledgeEdge.id).all()
    sources = session.query(KnowledgeSource).filter(KnowledgeSource.course_id == course_id).all()
    src_by_node: Dict[int, List[dict]] = {}
    doc_titles = {d.id: d.title for d in session.query(Document).filter(Document.course_id == course_id).all()}
    for s in sources:
        src_by_node.setdefault(s.node_id, []).append(
            {
                "source_id": s.id,
                "document_id": s.document_id,
                "document_title": doc_titles.get(s.document_id, ""),
                "chunk_id": s.chunk_id,
                "page": s.page,
                "quote": s.quote,
                "expression": s.expression,
            }
        )
    return {
        "nodes": [node_to_dict(n, src_by_node.get(n.id, [])) for n in nodes],
        "edges": [edge_to_dict(e) for e in edges],
    }


def node_to_dict(node: KnowledgeNode, sources: Optional[List[dict]] = None) -> dict:
    meta = node.meta or {}
    return {
        "id": node.id,
        "name": node.name,
        "canonical_name": node.canonical_name,
        "node_type": node.node_type,
        "description": node.description,
        "aliases": node.aliases or [],
        "difficulty": node.difficulty,
        "confidence": node.confidence,
        "is_learning_unit": bool(node.is_learning_unit),
        "unit_id": meta.get("unit_id"),
        "meta": meta,
        "sources": sources or [],
    }


def edge_to_dict(edge: KnowledgeEdge) -> dict:
    return {
        "id": edge.id,
        "source_id": edge.source_id,
        "target_id": edge.target_id,
        "relation_type": edge.relation_type,
        "weight": edge.weight,
        "evidence": edge.evidence or [],
        "meta": edge.meta or {},
    }
