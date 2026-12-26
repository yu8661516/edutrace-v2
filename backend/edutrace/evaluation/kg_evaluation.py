"""知识引擎评测：实体抽取、跨教材实体对齐（含消融）与来源可追溯性。

评测语料：内置三本《数据结构》教材（理论/实践/进阶），均为结构化 Markdown。
金标准（人工标注，见 GOLD_UNITS / GOLD_CLUSTERS）：
  - GOLD_UNITS：每本教材应抽取出的知识单元（节标题级）；
  - GOLD_CLUSTERS：同一知识身份在不同教材中的表述（如 哈希表 = 散列表）。

消融设置（同一份抽取结果，仅改变融合能力）：
  B0 关键词无融合       : 不做任何跨文档合并（每个实体各自成节点）
  B1 仅规范名精确匹配   : 只按规范名精确匹配合并，不识别别名/不做模糊匹配/不用 LLM
  B2 无 LLM 规则融合    : 完整规则（别名 + 候选评分）融合，关闭 LLM 语义判别
  Ours 完整融合         : 规则 + LLM 语义判别（离线无密钥时 LLM 不启用，数值与 B2 相同）
"""
from __future__ import annotations

import re
import tempfile
from collections import defaultdict
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from ..config import SAMPLE_DIR
from ..ingestion.chunker import build_chunks
from ..ingestion.extractor import extract_knowledge
from ..ingestion.parser import parse_file
from ..knowledge.fusion import get_graph
from ..llm import get_llm
from ..models import (
    Base,
    Course,
    Document,
    DocumentChunk,
    KnowledgeEdge,
    KnowledgeNode,
    KnowledgeSource,
    User,
)
from ..utils import hashed_embedding, strip_markdown
from .db_utils import close_eval_session, make_eval_session
from .metrics import mean, prf, safe_div

CORPUS_FILES = ["教材A_数据结构理论.md", "教材B_数据结构实践.md", "教材C_数据结构进阶.md"]

# 每本教材的金标准知识单元（节标题去掉编号后的名称）
GOLD_UNITS: Dict[str, List[str]] = {
    "教材A_数据结构理论.md": [
        "时间复杂度", "线性表", "栈", "队列", "递归", "树与二叉树", "查找", "二叉搜索树", "图", "排序", "哈希表",
    ],
    "教材B_数据结构实践.md": [
        "时间复杂度", "线性表", "栈", "树与二叉树", "查找", "排序", "哈希表", "双指针", "并查集",
    ],
    "教材C_数据结构进阶.md": [
        "线性表", "平衡二叉树", "散列表", "单调栈", "堆与优先队列", "最短路径",
    ],
}

# 同一知识身份的金标准对齐簇：(文件, 实体名)
GOLD_CLUSTERS: List[List[Tuple[str, str]]] = [
    [("教材A_数据结构理论.md", "时间复杂度"), ("教材B_数据结构实践.md", "时间复杂度")],
    [
        ("教材A_数据结构理论.md", "线性表"),
        ("教材B_数据结构实践.md", "线性表"),
        ("教材C_数据结构进阶.md", "线性表"),
    ],
    [("教材A_数据结构理论.md", "栈"), ("教材B_数据结构实践.md", "栈")],
    [("教材A_数据结构理论.md", "树与二叉树"), ("教材B_数据结构实践.md", "树与二叉树")],
    [("教材A_数据结构理论.md", "查找"), ("教材B_数据结构实践.md", "查找")],
    [("教材A_数据结构理论.md", "排序"), ("教材B_数据结构实践.md", "排序")],
    [
        ("教材A_数据结构理论.md", "哈希表"),
        ("教材B_数据结构实践.md", "哈希表"),
        ("教材C_数据结构进阶.md", "散列表"),
    ],
]

VARIANTS = [
    {
        "key": "B0_no_fusion",
        "name": "B0 关键词无融合",
        "desc": "每个实体独立成节点，不做跨文档合并（只保留来源）",
        "options": {"allow_merge": False, "allow_alias": False, "allow_fuzzy": False, "allow_llm": False},
    },
    {
        "key": "B1_exact_name",
        "name": "B1 仅规范名精确匹配",
        "desc": "仅按规范名精确匹配合并；不使用别名、候选评分与 LLM",
        "options": {"allow_merge": True, "allow_alias": False, "allow_fuzzy": False, "allow_llm": False},
    },
    {
        "key": "B2_no_llm",
        "name": "B2 无 LLM 规则融合",
        "desc": "别名 + 候选评分（S=αS_semantic+βS_name+γS_type+δS_relation）融合，关闭 LLM",
        "options": {"allow_merge": True, "allow_alias": True, "allow_fuzzy": True, "allow_llm": False},
    },
    {
        "key": "Ours",
        "name": "Ours 完整融合",
        "desc": "规则融合 + LLM 语义判别（当配置了可用 LLM 时生效）",
        "options": {"allow_merge": True, "allow_alias": True, "allow_fuzzy": True, "allow_llm": True},
    },
]


def _gold_pair_sets() -> Tuple[set, list]:
    positives = set()
    mentions = []
    for cluster in GOLD_CLUSTERS:
        mentions.extend(cluster)
        for i in range(len(cluster)):
            for j in range(i + 1, len(cluster)):
                a, b = cluster[i], cluster[j]
                positives.add(frozenset((a, b)))
    return positives, mentions


def _make_session(db_path: Path) -> Session:
    engine = create_engine("sqlite:///" + db_path.as_posix(), future=True)
    Base.metadata.create_all(bind=engine)
    return sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False, future=True)()


def _ingest_for_eval(session: Session, filename: str, options: dict, trace: list, llm=None) -> List[str]:
    path = SAMPLE_DIR / filename
    parsed = parse_file(path, path.name)
    doc = Document(
        user_id=1, course_id=1, title=parsed.title, filename=filename, doc_type=parsed.doc_type,
        page_count=max(1, parsed.page_count), char_count=sum(len(b.text or "") for b in parsed.blocks),
    )
    session.add(doc)
    session.flush()
    chunks: List[DocumentChunk] = []
    for cd in build_chunks(parsed.blocks):
        ch = DocumentChunk(
            document_id=doc.id, course_id=1, order_index=cd["order_index"], chapter=cd.get("chapter", ""),
            section=cd.get("section", ""), page_start=cd.get("page_start", 1), page_end=cd.get("page_end", 1),
            text=cd["text"], embedding=hashed_embedding(cd["text"]),
        )
        session.add(ch)
        chunks.append(ch)
    session.flush()
    extracted = extract_knowledge(parsed.blocks, parsed.title)
    from ..knowledge.fusion import fuse_document_graph

    fuse_document_graph(session, 1, doc, chunks, extracted, llm=llm, trace=trace, **options)
    session.flush()
    return [e.get("name") for e in extracted.get("entities", [])]


def _eval_variant(variant: dict, llm=None, use_llm_client: bool = False) -> dict:
    gold_positives, gold_mentions = _gold_pair_sets()
    gold_unit_by_doc = {f: set(names) for f, names in GOLD_UNITS.items()}

    session, engine, tmp = make_eval_session("edutrace_eval_kg_")
    try:
        session.add(User(id=1, name="eval"))
        session.add(Course(id=1, user_id=1, title="KG评测", goal="", depth="understand", time_budget_minutes=300))
        session.flush()

        trace: List[dict] = []
        extracted_by_doc: Dict[str, List[str]] = {}
        chunks_by_doc: Dict[int, List[DocumentChunk]] = {}
        for filename in CORPUS_FILES:
            llm_arg = llm if (use_llm_client and variant["options"]["allow_llm"]) else None
            extracted_by_doc[filename] = _ingest_for_eval(session, filename, variant["options"], trace, llm=llm_arg)

        # ---------- 1) 实体抽取质量（知识单元级，金标准=节标题单元）----------
        tp = fp = fn = 0
        for filename in CORPUS_FILES:
            # 只有真实抽取出的 unit 级实体才算；用 trace 过滤 is_learning_unit
            unit_pred = {
                t["name"] for t in trace if t["document_title"] and t["document_title"] == _doc_title(filename) and t["is_learning_unit"]
            }
            gold = gold_unit_by_doc[filename]
            tp += len(unit_pred & set(gold))
            fp += len(unit_pred - set(gold))
            fn += len(set(gold) - unit_pred)
        extraction = prf(tp, fp, fn)

        # ---------- 2) 跨教材实体对齐（成对指标）----------
        mention_to_node: Dict[Tuple[str, str], int] = {}
        name_to_key: Dict[Tuple[str, str], str] = {}
        for t in trace:
            doc_file = _file_for_title(t["document_title"])
            mention_to_node[(doc_file, t["name"])] = t["node_id"]
            name_to_key[(doc_file, t["name"])] = t["name"]

        # 系统判定为同一实体的所有跨文档实体对（限定在金标准提及集合内，
        # 避免把各节附属的“示例/常见误区”等非知识身份实体计入对齐分母）
        gold_mention_set = set(gold_mentions)
        by_node: Dict[int, List[Tuple[str, str]]] = defaultdict(list)
        for mention, node_id in mention_to_node.items():
            if mention in gold_mention_set:
                by_node[node_id].append(mention)
        gold_positive_keys = {frozenset(p) for p in gold_positives}
        aligned_tp = aligned_fp = 0
        merged_pairs: List[dict] = []
        for node_id, mentions in by_node.items():
            titles = sorted({m[0] for m in mentions})
            if len(mentions) < 2 or len(titles) < 2:
                continue
            for i in range(len(mentions)):
                for j in range(i + 1, len(mentions)):
                    a, b = mentions[i], mentions[j]
                    if a[0] == b[0]:
                        continue
                    pair = frozenset((a, b))
                    is_tp = pair in gold_positive_keys
                    aligned_tp += 1 if is_tp else 0
                    aligned_fp += 0 if is_tp else 1
                    merged_pairs.append({"pair": [list(a), list(b)], "correct": is_tp})

        # 召回：金标准正例对中，有多少被分到同一节点
        gold_tp = 0
        missed_gold: List[list] = []
        for pair in gold_positives:
            a, b = tuple(pair)
            na, nb = mention_to_node.get(a), mention_to_node.get(b)
            if na is not None and na == nb:
                gold_tp += 1
            else:
                missed_gold.append([list(a), list(b)])
        # 以金标准正例为 TP 全集：TP = 被正确合并的金标准对（忽略非金标准的误合并对 precision 的影响需计入 FP）
        aligned_fn = len(gold_positives) - gold_tp
        alignment = prf(gold_tp, aligned_fp, aligned_fn)
        alignment["merged_gold_pairs"] = gold_tp
        alignment["gold_pairs_total"] = len(gold_positives)
        alignment["error_merge_pairs"] = aligned_fp
        alignment["error_merge_rate"] = round(safe_div(aligned_fp, aligned_tp + aligned_fp), 4)
        alignment["missed_gold_pairs"] = missed_gold
        alignment["merged_pairs_sample"] = merged_pairs[:30]

        # 每个金标准簇的实际落点（便于报告展示消融差异）
        cluster_detail = []
        for cluster in GOLD_CLUSTERS:
            nodes = [mention_to_node.get(m) for m in cluster]
            cluster_detail.append(
                {
                    "label": " = ".join(f"{f.replace('教材', '').replace('_数据结构', '').split('.')[0]}·{n}" for f, n in cluster),
                    "node_ids": nodes,
                    "merged": len(set(n for n in nodes if n is not None)) == 1 and all(n is not None for n in nodes),
                }
            )

        # ---------- 3) 来源可追溯 / 多表述保留 ----------
        chunks = {c.id: c for c in session.query(DocumentChunk).all()}
        sources = session.query(KnowledgeSource).all()
        valid_src = 0
        invalid_examples = []
        for s in sources:
            ch = chunks.get(s.chunk_id)
            reason = ""
            if ch is None:
                reason = "chunk 缺失"
            elif ch.document_id != s.document_id:
                reason = "chunk 不属于该来源文档"
            else:
                chunk_norm = re.sub(r"\s+", "", strip_markdown(ch.text or ""))
                expr_norm = re.sub(r"\s+", "", strip_markdown(s.expression or ""))
                quote_norm = re.sub(r"\s+", "", strip_markdown(s.quote or ""))
                probe_expr = expr_norm[:12] or quote_norm[:12]
                probe_quote = quote_norm[:12]
                if len(probe_expr) >= 6 and probe_expr in chunk_norm:
                    valid_src += 1
                elif len(probe_quote) >= 6 and probe_quote in chunk_norm:
                    valid_src += 1
                else:
                    reason = "引文/表述前 12 字无法在片段中定位"
            if reason and len(invalid_examples) < 5:
                invalid_examples.append({"source_id": s.id, "reason": reason, "quote": (s.quote or "")[:40]})
        unit_nodes = session.query(KnowledgeNode).filter(KnowledgeNode.is_learning_unit == True).all()  # noqa: E712
        src_by_node = defaultdict(list)
        for s in sources:
            src_by_node[s.node_id].append(s)
        unit_with_src = sum(1 for n in unit_nodes if src_by_node.get(n.id))
        # 同一知识身份被多本教材提及时，是否保留来自不同教材的多份表述
        multi_doc_nodes = []
        for n in session.query(KnowledgeNode).all():
            docs_for_node = {s.document_id for s in src_by_node.get(n.id, [])}
            if len(docs_for_node) >= 2:
                exprs = (n.meta or {}).get("expressions", []) or []
                multi_doc_nodes.append(
                    {
                        "name": n.name,
                        "documents": len(docs_for_node),
                        "expressions": len(exprs),
                        "distinct_expressions": len({(e.get("document_id"), e.get("description")) for e in exprs}),
                        "example": (exprs[0].get("description") or "")[:60] if exprs else "",
                    }
                )
        multi_doc_nodes.sort(key=lambda x: (-x["documents"], x["name"]))
        traceability = {
            "total_sources": len(sources),
            "valid_chunk_quote_sources": valid_src,
            "source_traceability_rate": round(safe_div(valid_src, len(sources)), 4),
            "unit_nodes": len(unit_nodes),
            "unit_nodes_with_source": unit_with_src,
            "unit_source_coverage": round(safe_div(unit_with_src, len(unit_nodes)), 4),
            "multi_document_nodes": len(multi_doc_nodes),
            "multi_document_nodes_with_multiple_expressions": sum(1 for x in multi_doc_nodes if x["expressions"] >= 2),
            "multi_document_examples": multi_doc_nodes[:8],
            "invalid_source_examples": invalid_examples,
        }

        graph = get_graph(session, 1)
        used_llm = bool(use_llm_client and variant["options"]["allow_llm"] and llm is not None and getattr(llm, "enabled", False))
        result = {
            "key": variant["key"],
            "name": variant["name"],
            "desc": variant["desc"],
            "llm_used": used_llm,
            "graph": {
                "nodes": len(graph["nodes"]),
                "edges": len(graph["edges"]),
                "learning_unit_nodes": len(unit_nodes),
                "prerequisite_edges": session.query(KnowledgeEdge).filter(KnowledgeEdge.relation_type == "prerequisite").count(),
            },
            "extraction": extraction,
            "alignment": alignment,
            "traceability": traceability,
            "clusters": cluster_detail,
        }
        return result
    finally:
        close_eval_session(session, engine, tmp)


_TITLE_TO_FILE = {
    "数据结构理论": "教材A_数据结构理论.md",
    "数据结构实践": "教材B_数据结构实践.md",
    "数据结构进阶": "教材C_数据结构进阶.md",
}


def _doc_title(filename: str) -> str:
    for title, f in _TITLE_TO_FILE.items():
        if f == filename:
            return title
    return ""


def _file_for_title(title: str) -> str:
    return _TITLE_TO_FILE.get(title, title)


def run_kg_evaluation() -> dict:
    llm = get_llm()
    variants = []
    for v in VARIANTS:
        variants.append(_eval_variant(v, llm=llm, use_llm_client=(v["key"] == "Ours")))
    ours = next(v for v in variants if v["key"] == "Ours")
    b2 = next(v for v in variants if v["key"] == "B2_no_llm")
    llm_on = bool(getattr(llm, "enabled", False))
    # 明确区分“完整方案”和“本次实测方案”：未启用 LLM 时标记为 Ours-heuristic
    for v in variants:
        if v["key"] == "Ours":
            if llm_on:
                v["name"] = "Ours+LLM（规则融合 + LLM 语义判别）"
                v["desc"] = "规则融合 + LLM 语义判别（本次 LLM 实际参与：是）"
            else:
                v["name"] = "Ours-heuristic（规则融合，未启用 LLM）"
                v["desc"] = "规则融合 + LLM 语义判别（本次 LLM 实际参与：否，未提供 API Key）"

    # 跨变体对比表
    table = [
        {
            "key": v["key"],
            "name": v["name"],
            "精确实体对齐 P": v["alignment"]["precision"],
            "R": v["alignment"]["recall"],
            "F1": v["alignment"]["f1"],
            "误合并对数": v["alignment"]["error_merge_pairs"],
            "图节点数": v["graph"]["nodes"],
            "图边数": v["graph"]["edges"],
            "来源可追溯率": v["traceability"]["source_traceability_rate"],
        }
        for v in variants
    ]
    notes = []
    if not llm_on:
        notes.append(
            "当前环境未配置可用 LLM，Ours 的 LLM 语义判别分支未触发，因此本次实测结果标记为 Ours-heuristic（与 B2 无 LLM 规则融合相同）；"
            "Ours+LLM 属于完整设计方案，配置 EDUTRACE_LLM_API_KEY 等环境变量后重跑即可得到带 LLM 的实测结果。"
        )
    return {
        "corpus": CORPUS_FILES,
        "gold": {
            "unit_counts": {f: len(names) for f, names in GOLD_UNITS.items()},
            "alignment_clusters": [[list(m) for m in c] for c in GOLD_CLUSTERS],
            "gold_positive_pairs": sum(len(c) * (len(c) - 1) // 2 for c in GOLD_CLUSTERS),
        },
        "llm_enabled": bool(getattr(llm, "enabled", False)),
        "variants": variants,
        "table": table,
        "notes": notes,
    }
