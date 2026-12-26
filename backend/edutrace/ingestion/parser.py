"""通用教材文档解析：支持 Markdown/TXT、PDF（可提取文本）、DOCX。

解析结果保留标题层级、列表、公式/例题/误区标记、页码等结构信息，
而不是直接切成无结构的文本块。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

from ..utils import nfkc, strip_markdown

LINES_PER_PAGE = 45  # 纯文本/Markdown 无真实页码时的估算值


@dataclass
class Block:
    type: str  # heading / paragraph / list_item / formula / table / example / exercise
    text: str
    level: int = 0
    page: int = 1
    order_index: int = 0
    meta: Dict = field(default_factory=dict)


@dataclass
class ParsedDocument:
    title: str
    doc_type: str
    blocks: List[Block]
    page_count: int = 1


def _read_text(path: Path) -> str:
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "utf-8", "gb18030", "gbk", "latin-1"):
        try:
            return raw.decode(enc)
        except Exception:
            continue
    return raw.decode("utf-8", errors="ignore")


_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_BULLET_RE = re.compile(r"^\s{0,3}(?:[-*+•·]|\d+[.)、])\s+(.+)$")
_PLAIN_HEADING_RE = re.compile(
    r"^(第[一二三四五六七八九十百0-9]+[章节部分讲]|\d+(?:\.\d+){1,3}\s+\S|Chapter\s+\d+)",
    re.I,
)


def _classify_paragraph(text: str) -> str:
    plain = strip_markdown(text)
    if re.match(r"^(例|示例|案例)\s*\d*\s*[：:]", plain):
        return "example"
    if re.match(r"^(公式|定理|推论)\s*\d*\s*[：:]", plain):
        return "formula"
    if re.match(r"^(习题|练习|思考题)\s*\d*\s*[：:]", plain):
        return "exercise"
    return "paragraph"


def _parse_markdown(text: str, doc_title: str) -> ParsedDocument:
    blocks: List[Block] = []
    buf: List[str] = []
    table_buf: List[str] = []
    order = 0

    def page_of(line_no: int) -> int:
        return line_no // LINES_PER_PAGE + 1

    def emit(kind: str, content: str, level: int = 0, page: int = 1, meta: Optional[dict] = None):
        nonlocal order
        content = content.strip()
        if not content:
            return
        blocks.append(Block(type=kind, text=content, level=level, page=page, order_index=order, meta=meta or {}))
        order += 1

    def flush_buf(line_no: int):
        nonlocal buf
        if buf:
            joined = " ".join(x.strip() for x in buf if x.strip()).strip()
            if joined:
                emit(_classify_paragraph(joined), joined, page=page_of(line_no))
            buf = []

    def flush_table(line_no: int):
        nonlocal table_buf
        if table_buf:
            rows = []
            for row in table_buf:
                cells = [c.strip() for c in row.strip().strip("|").split("|")]
                if all(re.match(r"^:?-{2,}:?$", c or "") for c in cells if c):
                    continue
                rows.append(" | ".join(cells))
            emit("table", "\n".join(rows), page=page_of(line_no))
            table_buf = []

    lines = text.splitlines()
    first_h1 = ""
    for idx, line in enumerate(lines):
        line_no = idx
        stripped = line.rstrip()
        hm = _HEADING_RE.match(stripped)
        if hm:
            flush_buf(line_no)
            flush_table(line_no)
            level = len(hm.group(1))
            title = strip_markdown(hm.group(2))
            if level == 1 and not first_h1:
                first_h1 = title
            emit("heading", title, level=level, page=page_of(line_no))
            continue
        if stripped.strip().startswith("|") and stripped.strip().endswith("|"):
            flush_buf(line_no)
            table_buf.append(stripped)
            continue
        if table_buf:
            flush_table(line_no)
        bm = _BULLET_RE.match(stripped)
        if bm:
            flush_buf(line_no)
            raw_item = bm.group(1).strip()
            # 保留行内 ** 标记，供知识抽取识别术语与定义
            emit("list_item", raw_item, page=page_of(line_no))
            continue
        if stripped.strip().startswith("```"):
            flush_buf(line_no)
            continue
        # 无明显 # 的章节标题（例如纯文本教材）
        plain_line = strip_markdown(stripped).strip()
        if plain_line and len(plain_line) <= 100 and _PLAIN_HEADING_RE.match(plain_line) and not re.search(r"[。；;.]$", plain_line):
            flush_buf(line_no)
            emit("heading", plain_line, level=3 if re.match(r"^\d+\.\d", plain_line) else 2, page=page_of(line_no))
            continue
        if not stripped.strip():
            flush_buf(line_no)
            flush_table(line_no)
            continue
        # 行内是独立标记行（如 "定义：..." / "先修知识：..."）时保留为独立段落
        if re.match(r"^(定义|先修知识|前置知识|相关概念|常见误区|误区|易错点|公式|例|示例|案例)\s*[：:]", plain_line):
            flush_buf(line_no)
            emit(_classify_paragraph(plain_line), plain_line, page=page_of(line_no))
            continue
        buf.append(stripped)
    flush_buf(len(lines))
    flush_table(len(lines))

    title = first_h1 or doc_title
    page_count = max([b.page for b in blocks] + [1])
    return ParsedDocument(title=title, doc_type="md", blocks=blocks, page_count=page_count)


def _parse_pdf(path: Path, doc_title: str) -> ParsedDocument:
    import fitz  # PyMuPDF

    doc = fitz.open(str(path))
    raw_blocks = []  # (page, text, max_size)
    all_sizes: List[float] = []
    for p_idx, page in enumerate(doc):
        try:
            data = page.get_text("dict")
        except Exception:
            data = {"blocks": []}
        for blk in data.get("blocks", []):
            if blk.get("type") != 0:
                continue
            lines = []
            max_size = 0.0
            for ln in blk.get("lines", []):
                spans = ln.get("spans", [])
                text = "".join(s.get("text", "") for s in spans).strip()
                if not text:
                    continue
                lines.append(text)
                for s in spans:
                    sz = float(s.get("size", 10))
                    max_size = max(max_size, sz)
                    all_sizes.append(sz)
            if lines:
                raw_blocks.append((p_idx + 1, " ".join(lines), max_size))
    all_sizes.sort()
    median = all_sizes[len(all_sizes) // 2] if all_sizes else 10.0
    blocks: List[Block] = []
    for i, (page, text, size) in enumerate(raw_blocks):
        text = re.sub(r"\s+", " ", text).strip()
        if not text:
            continue
        if size >= median * 1.25 and len(text) <= 90:
            level = 2 if size >= median * 1.5 else 3
            blocks.append(Block("heading", text, level=level, page=page, order_index=len(blocks)))
        elif _BULLET_RE.match(text):
            blocks.append(Block("list_item", _BULLET_RE.match(text).group(1), page=page, order_index=len(blocks)))
        else:
            # 段落内再按标记行拆分
            blocks.append(Block(_classify_paragraph(text), text, page=page, order_index=len(blocks)))
    title = doc_title
    if blocks and blocks[0].type == "heading":
        title = blocks[0].text
    return ParsedDocument(title=title, doc_type="pdf", blocks=blocks, page_count=len(doc))


def _parse_docx(path: Path, doc_title: str) -> ParsedDocument:
    import docx  # python-docx

    d = docx.Document(str(path))
    blocks: List[Block] = []
    first_h1 = ""
    for p in d.paragraphs:
        text = (p.text or "").strip()
        if not text:
            continue
        style = (p.style.name if p.style is not None else "") or ""
        page = len(blocks) // LINES_PER_PAGE + 1
        if style.lower().startswith("heading"):
            m = re.search(r"(\d+)", style)
            level = int(m.group(1)) if m else 2
            if level == 1 and not first_h1:
                first_h1 = text
            blocks.append(Block("heading", text, level=level, page=page, order_index=len(blocks)))
        elif "list" in style.lower() or _BULLET_RE.match(text):
            m = _BULLET_RE.match(text)
            item = m.group(1) if m else text
            blocks.append(Block("list_item", item, page=page, order_index=len(blocks)))
        else:
            blocks.append(Block(_classify_paragraph(text), text, page=page, order_index=len(blocks)))
    for table in d.tables:
        rows = [" | ".join(cell.text.strip() for cell in row.cells) for row in table.rows]
        blocks.append(Block("table", "\n".join(rows), page=len(blocks) // LINES_PER_PAGE + 1, order_index=len(blocks)))
    title = first_h1 or doc_title
    page_count = max([b.page for b in blocks] + [1])
    return ParsedDocument(title=title, doc_type="docx", blocks=blocks, page_count=page_count)


def parse_file(path, filename: Optional[str] = None) -> ParsedDocument:
    path = Path(path)
    filename = filename or path.name
    stem = Path(filename).stem
    ext = path.suffix.lower().lstrip(".")
    if ext in {"md", "markdown", "txt"}:
        text = _read_text(path)
        parsed = _parse_markdown(text, stem)
        parsed.doc_type = ext
        return parsed
    if ext == "pdf":
        return _parse_pdf(path, stem)
    if ext == "docx":
        return _parse_docx(path, stem)
    # 未知类型按纯文本尝试
    text = _read_text(path)
    parsed = _parse_markdown(text, stem)
    parsed.doc_type = "txt"
    return parsed
