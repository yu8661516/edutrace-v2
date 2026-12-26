"""文档处理与课程构建流水线：解析 -> 分块 -> 知识抽取 -> 知识融合 -> 单元构建 -> 课程编排 -> 跨课程迁移。"""
from __future__ import annotations

import re
import uuid
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from .config import UPLOAD_DIR, normalize_depth
from .curriculum.compiler import compile_course
from .curriculum.unit_builder import build_units
from .ingestion.chunker import build_chunks
from .ingestion.extractor import extract_knowledge
from .ingestion.parser import parse_file
from .knowledge.fusion import fuse_document_graph
from .llm import get_llm
from .memory.migration import migrate_prior_knowledge
from .models import Course, Document, DocumentChunk, KnowledgeEdge, KnowledgeNode, User, utcnow
from .utils import hashed_embedding


def ensure_user(session: Session, user_id: int = 1, name: str = "学习者") -> User:
    user = session.get(User, user_id)
    if user is None:
        user = User(id=user_id, name=name)
        session.add(user)
        session.flush()
    return user


def _safe_filename(name: str) -> str:
    base = Path(name or "document.txt").name
    base = re.sub(r"[^\w\u4e00-\u9fff.\-]+", "_", base).strip("._") or "document.txt"
    return base[:120]


def _save_upload(filename: str, content: bytes, course_id: int) -> Path:
    safe = _safe_filename(filename)
    path = UPLOAD_DIR / f"course{course_id}_{uuid.uuid4().hex[:10]}_{safe}"
    path.write_bytes(content)
    return path


def ingest_document(
    session: Session,
    course: Course,
    filename: str,
    content: bytes,
    llm=None,
) -> Tuple[Document, dict]:
    """解析并融合单本教材。可独立调用以支持增量加入资料。"""
    llm = llm or get_llm()
    path = _save_upload(filename, content, course.id)
    parsed = parse_file(path, filename)
    blocks = parsed.blocks
    chunk_dicts = build_chunks(blocks)

    title = parsed.title or Path(filename).stem
    document = Document(
        user_id=course.user_id,
        course_id=course.id,
        title=title,
        filename=filename,
        doc_type=parsed.doc_type,
        status="parsed",
        page_count=max(1, parsed.page_count),
        char_count=sum(len(b.text or "") for b in blocks),
        meta={"source_path": str(path), "block_count": len(blocks), "block_types": {}},
    )
    types: Dict[str, int] = {}
    for b in blocks:
        types[b.type] = types.get(b.type, 0) + 1
    document.meta = {**document.meta, "block_types": types}
    session.add(document)
    session.flush()

    chunks: List[DocumentChunk] = []
    for cd in chunk_dicts:
        chunk = DocumentChunk(
            document_id=document.id,
            course_id=course.id,
            order_index=cd["order_index"],
            chapter=cd.get("chapter", ""),
            section=cd.get("section", ""),
            page_start=cd.get("page_start", 1),
            page_end=cd.get("page_end", 1),
            text=cd["text"],
            embedding=hashed_embedding(cd["text"]),
            meta=cd.get("meta", {}),
        )
        session.add(chunk)
        chunks.append(chunk)
    session.flush()

    extracted = extract_knowledge(blocks, title, llm)
    stats = fuse_document_graph(session, course.id, document, chunks, extracted, llm=llm)
    document.status = "indexed"
    document.meta = {
        **(document.meta or {}),
        "extraction_mode": extracted.get("mode"),
        "extraction_stats": extracted.get("stats", {}),
        "fusion": stats,
        "entity_count": len(extracted.get("entities", [])),
        "relation_count": len(extracted.get("relations", [])),
        "chunk_count": len(chunks),
    }
    session.flush()
    return document, stats


def build_course_from_files(
    session: Session,
    user_id: int,
    title: str,
    goal: str,
    depth: str,
    time_budget_minutes: int,
    preferences: Optional[dict],
    files: List[dict],
    llm=None,
) -> Course:
    """根据上传教材构建完整课程。files: [{"filename": str, "content": bytes}]"""
    depth = normalize_depth(depth)
    ensure_user(session, user_id)
    llm = llm or get_llm()
    course = Course(
        user_id=user_id,
        title=title or "未命名课程",
        goal=goal or "",
        depth=depth or "apply",
        time_budget_minutes=int(time_budget_minutes or 240),
        preferences=preferences or {},
        status="processing",
        meta={
            "steps": [],
            "llm": llm.status(),
            "extraction_mode": llm.mode,
        },
    )
    session.add(course)
    session.flush()

    meta = dict(course.meta or {})
    documents_meta = []
    try:
        if not files:
            raise ValueError("请至少上传一份教材资料")
        for i, f in enumerate(files):
            filename = f.get("filename") or f"document_{i + 1}.txt"
            content = f.get("content") or b""
            if not content:
                continue
            doc, stats = ingest_document(session, course, filename, content, llm=llm)
            documents_meta.append(
                {
                    "id": doc.id,
                    "title": doc.title,
                    "filename": doc.filename,
                    "doc_type": doc.doc_type,
                    "pages": doc.page_count,
                    "chars": doc.char_count,
                    "chunks": (doc.meta or {}).get("chunk_count"),
                    "extraction_mode": (doc.meta or {}).get("extraction_mode"),
                    "extraction_stats": (doc.meta or {}).get("extraction_stats", {}),
                    "fusion": {
                        "input_entities": stats["input_entities"],
                        "input_relations": stats["input_relations"],
                        "new_nodes": stats["new_nodes"],
                        "merged_nodes": stats["merged_nodes"],
                        "aliases_merged": stats["aliases_merged"],
                        "relations_added": stats["relations_added"],
                        "relations_merged": stats["relations_merged"],
                        "unresolved_relations": stats["unresolved_relations"],
                        "llm_calls": stats.get("llm_calls", 0),
                        "llm_merges": stats.get("llm_merges", 0),
                        "llm_rejects": stats.get("llm_rejects", 0),
                        "llm_alias_checks": stats.get("llm_alias_checks", 0),
                        "fuzzy_candidates": stats["fuzzy_candidates"][:5],
                    },
                }
            )
            meta["steps"].append(
                {
                    "step": "ingest", "name": f"解析并抽取《{doc.title}》",
                    "status": "done", "detail": f"新增实体 {stats['new_nodes']}，合并 {stats['merged_nodes']}",
                }
            )
        if not documents_meta:
            raise ValueError("上传的文件内容为空")

        units = build_units(session, course.id)
        meta["unit_count"] = len(units)
        meta["steps"].append({"step": "units", "name": "构建可学习知识单元", "status": "done", "detail": f"生成 {len(units)} 个知识单元"})
        meta["documents"] = documents_meta

        # 图统计
        total_nodes = session.query(KnowledgeNode).filter(KnowledgeNode.course_id == course.id).count()
        total_edges = session.query(KnowledgeEdge).filter(KnowledgeEdge.course_id == course.id).count()
        agg_new = sum(d["fusion"]["new_nodes"] for d in documents_meta)
        agg_merged = sum(d["fusion"]["merged_nodes"] for d in documents_meta)
        agg_aliases = sum(d["fusion"]["aliases_merged"] for d in documents_meta)
        agg_rel_added = sum(d["fusion"]["relations_added"] for d in documents_meta)
        agg_rel_merged = sum(d["fusion"]["relations_merged"] for d in documents_meta)
        unresolved = [u for d in documents_meta for u in d["fusion"]["unresolved_relations"]]
        fusion_calls = sum(d["fusion"].get("llm_calls", 0) for d in documents_meta)
        meta["graph_stats"] = {
            "nodes": total_nodes,
            "edges": total_edges,
            "units": len(units),
            "input_entities": sum(d["fusion"]["input_entities"] for d in documents_meta),
            "new_nodes_total": agg_new,
            "merged_nodes_total": agg_merged,
            "aliases_merged_total": agg_aliases,
            "relations_added_total": agg_rel_added,
            "relations_merged_total": agg_rel_merged,
            "llm_fusion_calls": fusion_calls,
            "llm_fusion_merges": sum(d["fusion"].get("llm_merges", 0) for d in documents_meta),
            "llm_fusion_rejects": sum(d["fusion"].get("llm_rejects", 0) for d in documents_meta),
            "unresolved_relations": unresolved[:10],
        }
        # 先写入 meta，compile_course 会保留并追加 compile_report
        course.meta = meta
        session.flush()

        report = compile_course(session, course)
        meta = dict(course.meta or {})
        meta["steps"].append(
            {
                "step": "compile", "name": "自主课程编排",
                "status": "done",
                "detail": f"{report['task_count']} 个教学任务，预计 {report['total_estimated_minutes']} 分钟",
            }
        )
        migration = migrate_prior_knowledge(session, user_id, course)
        meta["migration"] = migration
        meta["steps"].append(
            {
                "step": "migrate", "name": "跨课程记忆迁移",
                "status": "done",
                "detail": f"继承 {len(migration['inherited'])} 个单元，待诊断 {len(migration['diagnostic_required'])} 个单元",
            }
        )
        meta["llm"] = llm.status()
        meta["extraction_mode"] = llm.mode
        course.meta = meta
        course.status = "ready"
        course.updated_at = utcnow()
        session.flush()
        return course
    except Exception as exc:
        meta = dict(course.meta or {})
        meta["error"] = f"{type(exc).__name__}: {exc}"
        meta["steps"].append({"step": "error", "name": "构建失败", "status": "failed", "detail": str(exc)})
        course.meta = meta
        course.status = "failed"
        session.flush()
        raise
