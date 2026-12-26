"""知识引擎测试：解析 -> 分块 -> 抽取 -> 融合 -> 图谱。"""
from __future__ import annotations

from edutrace.ingestion.chunker import build_chunks
from edutrace.ingestion.extractor import extract_knowledge
from edutrace.ingestion.parser import parse_file
from edutrace.knowledge.fusion import fuse_document_graph, get_graph
from edutrace.models import Course, Document, DocumentChunk, KnowledgeEdge, KnowledgeNode, KnowledgeSource, User
from edutrace.utils import hashed_embedding

from .conftest import SAMPLE_DIR


def _load(db, course_id, filename):
    path = SAMPLE_DIR / filename
    parsed = parse_file(path, filename)
    doc = Document(course_id=course_id, title=parsed.title, filename=filename, doc_type=parsed.doc_type,
                   page_count=parsed.page_count, char_count=sum(len(b.text) for b in parsed.blocks))
    db.add(doc)
    db.flush()
    chunks = []
    for cd in build_chunks(parsed.blocks):
        ch = DocumentChunk(document_id=doc.id, course_id=course_id, order_index=cd["order_index"],
                           chapter=cd["chapter"], section=cd["section"], page_start=cd["page_start"],
                           page_end=cd["page_end"], text=cd["text"], embedding=hashed_embedding(cd["text"]))
        db.add(ch)
        chunks.append(ch)
    db.flush()
    return parsed, doc, chunks


def test_parser_recognizes_markdown_structure():
    path = SAMPLE_DIR / "教材A_数据结构理论.md"
    parsed = parse_file(path, path.name)
    assert parsed.title == "数据结构理论"
    assert parsed.doc_type == "md"
    types = {b.type for b in parsed.blocks}
    assert {"heading", "paragraph", "list_item", "example", "formula"} <= types
    texts = [b.text for b in parsed.blocks]
    assert any(t.startswith("常见误区:") for t in texts)  # 标记行保留为独立段落（NFKC 归一化冒号）
    assert any(t.startswith("定义:") for t in texts)
    headings = [b.text for b in parsed.blocks if b.type == "heading"]
    assert any("时间复杂度" in h for h in headings)
    assert parsed.page_count >= 1


def test_parser_recognizes_long_numbered_plain_text_sections(tmp_path):
    """真实教材的纯文本编号小节标题可能超过 60 字符（如 2.1 How Individuals Make Choices Based on Their Budget Constraint）。"""
    f = tmp_path / "real_textbook.txt"
    f.write_text(
        "Chapter 1 Foundations\n\n"
        "1.1 A Short Section\n\n"
        "Economics is the study of how people make decisions under scarcity.\n\n"
        "2.1 How Individuals Make Choices Based on Their Budget Constraint\n\n"
        "A budget constraint shows the combinations of goods a consumer can afford.\n",
        encoding="utf-8",
    )
    parsed = parse_file(f, f.name)
    headings = [b.text for b in parsed.blocks if b.type == "heading"]
    assert any(h.startswith("Chapter 1") for h in headings)
    assert "1.1 A Short Section" in headings
    assert "2.1 How Individuals Make Choices Based on Their Budget Constraint" in headings


def test_chunker_preserves_heading_path_and_pages():
    parsed = parse_file(SAMPLE_DIR / "教材A_数据结构理论.md", "教材A_数据结构理论.md")
    chunks = build_chunks(parsed.blocks, max_chars=1200)
    assert chunks
    target = next(c for c in chunks if "大O记号" in c["text"])
    assert target["chapter"] == "绪论"
    assert target["section"] == "时间复杂度"
    assert target["page_start"] >= 1
    combined = "\n".join(c["text"] for c in chunks)
    assert "核心概念：**大O记号**" in combined


def test_extractor_builds_unit_entities_prereqs_and_details():
    parsed = parse_file(SAMPLE_DIR / "教材A_数据结构理论.md", "教材A_数据结构理论.md")
    extracted = extract_knowledge(parsed.blocks, parsed.title)
    assert extracted["mode"] == "heuristic"
    names = {e["name"]: e for e in extracted["entities"]}
    assert "时间复杂度" in names and names["时间复杂度"]["is_learning_unit"] is True
    assert "大O记号" in names and names["大O记号"]["is_learning_unit"] is False
    rels = {(r["source"], r["target"], r["type"]) for r in extracted["relations"]}
    assert ("哈希表", "查找", "prerequisite") in rels or any(
        r["type"] == "prerequisite" and r["source"] == "哈希表" and "查找" in r["target"] for r in extracted["relations"]
    )
    assert ("大O记号", "时间复杂度", "part_of") in rels


def test_fusion_merges_overlapping_textbooks_and_keeps_sources(db):
    db.add(User(id=1, name="t"))
    course = Course(id=1, user_id=1, title="c", goal="g", depth="apply", time_budget_minutes=200, status="processing")
    db.add(course)
    db.flush()

    parsed_a, doc_a, chunks_a = _load(db, 1, "教材A_数据结构理论.md")
    ext_a = extract_knowledge(parsed_a.blocks, parsed_a.title)
    stats_a = fuse_document_graph(db, 1, doc_a, chunks_a, ext_a)
    assert stats_a["new_nodes"] > 20

    parsed_b, doc_b, chunks_b = _load(db, 1, "教材B_数据结构实践.md")
    ext_b = extract_knowledge(parsed_b.blocks, parsed_b.title)
    stats_b = fuse_document_graph(db, 1, doc_b, chunks_b, ext_b)
    # 重叠单元应被融合，而不是重复创建
    assert stats_b["merged_nodes"] >= 5
    assert stats_b["new_nodes"] < len(ext_b["entities"])
    nodes = db.query(KnowledgeNode).filter(KnowledgeNode.course_id == 1, KnowledgeNode.name == "时间复杂度").all()
    assert len(nodes) == 1
    node = nodes[0]
    # 两个教材的不同表述/来源都保留
    src_doc_ids = {s.document_id for s in db.query(KnowledgeSource).filter(KnowledgeSource.node_id == node.id).all()}
    assert src_doc_ids == {doc_a.id, doc_b.id}
    expressions = (node.meta or {}).get("expressions", [])
    assert len(expressions) >= 2
    # 融合为单节点后仍至少保留一份描述
    assert "时间复杂度" in node.description

    graph = get_graph(db, 1)
    assert len(graph["nodes"]) == db.query(KnowledgeNode).filter(KnowledgeNode.course_id == 1).count()
    assert len(graph["edges"]) > 20
    # 来源可追溯：每个单元级节点都有来源引用
    unit_nodes = [n for n in graph["nodes"] if n["is_learning_unit"]]
    assert unit_nodes and all(n["sources"] for n in unit_nodes)
    # 边的证据包含来源文档
    edge = db.query(KnowledgeEdge).filter(KnowledgeEdge.course_id == 1).first()
    assert edge.evidence and edge.evidence[0]["document_id"] in {doc_a.id, doc_b.id}


def test_fusion_keeps_unit_and_detail_with_same_name_separate(db):
    """粒度保护：章节级学习单元与同名细粒度实体不应合并，避免细节节点被提升为单元或单元被降级。"""
    from edutrace.models import TaskDependency  # noqa: F401
    from edutrace.utils import hashed_embedding

    parsed = parse_file(SAMPLE_DIR / "教材A_数据结构理论.md", "教材A_数据结构理论.md")
    course = Course(id=None, user_id=1, title="粒度保护", goal="", depth="apply", time_budget_minutes=200, status="ready")
    db.add(course)
    db.flush()
    doc = Document(course_id=course.id, title="粒度测试", filename="粒度测试.md", doc_type="md")
    db.add(doc)
    db.flush()
    chunks = []
    for cd in build_chunks(parsed.blocks):
        ch = DocumentChunk(document_id=doc.id, course_id=course.id, order_index=cd["order_index"], chapter=cd["chapter"],
                           section=cd["section"], page_start=cd["page_start"], page_end=cd["page_end"],
                           text=cd["text"], embedding=hashed_embedding(cd["text"]))
        db.add(ch)
        chunks.append(ch)
    db.flush()
    base = {
        "aliases": [], "node_type": "Concept", "description": "栈是一种只允许在一端插入和删除的线性表，遵循后进先出。",
        "source_quote": "栈是一种只允许在一端进行插入和删除操作的线性表", "page": 1, "section": "栈", "difficulty": 2,
    }
    detail = {**base, "name": "栈", "is_learning_unit": False, "role": "detail", "unit_name": ""}
    fuse_document_graph(db, course.id, doc, chunks, {"mode": "heuristic", "entities": [detail], "relations": []})
    db.flush()
    unit = {**base, "name": "栈", "is_learning_unit": True, "role": "unit", "unit_name": "栈"}
    stats = fuse_document_graph(db, course.id, doc, chunks, {"mode": "heuristic", "entities": [unit], "relations": []})
    db.flush()
    nodes = db.query(KnowledgeNode).filter(KnowledgeNode.course_id == course.id, KnowledgeNode.name == "栈").all()
    assert len(nodes) == 2
    assert {bool(n.is_learning_unit) for n in nodes} == {True, False}
    assert stats["new_nodes"] == 1 and stats["merged_nodes"] == 0


def test_non_cs_material_is_processed_generically(db):
    """学科无关性：经济学教材同样能抽取单元与先修关系，无需改代码。"""
    parsed = parse_file(SAMPLE_DIR / "教材D_经济学原理.md", "教材D_经济学原理.md")
    extracted = extract_knowledge(parsed.blocks, parsed.title)
    names = {e["name"] for e in extracted["entities"] if e.get("is_learning_unit")}
    assert {"机会成本", "供给与需求", "弹性", "市场失灵"} <= names
    rels = {(r["source"], r["target"], r["type"]) for r in extracted["relations"]}
    assert ("弹性", "供给与需求", "prerequisite") in rels
