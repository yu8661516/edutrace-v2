"""结构化分块：保留章节路径、页码范围，供检索与来源追溯使用。"""
from __future__ import annotations

from typing import Dict, List

from ..utils import strip_markdown, strip_numbering
from .parser import Block


def build_chunks(blocks: List[Block], max_chars: int = 1800) -> List[dict]:
    chunks: List[dict] = []
    stack: List[dict] = []  # {level, text}
    current: dict | None = None

    def heading_path() -> List[str]:
        return [h["text"] for h in stack]

    def chapter_title() -> str:
        for h in stack:
            if h["level"] >= 2:
                return h["text"]
        return ""

    def section_title() -> str:
        for h in reversed(stack):
            if h["level"] >= 2:
                return h["text"]
        return ""

    def start_current(first_line: str = "", page: int = 1):
        nonlocal current
        current = {
            "chapter": chapter_title(),
            "section": section_title(),
            "heading_path": heading_path(),
            "lines": [first_line] if first_line else [],
            "page_start": page,
            "page_end": page,
        }

    def flush():
        nonlocal current
        if current is None:
            return
        text = "\n".join(x for x in current["lines"] if x is not None).strip()
        if text:
            chunks.append(
                {
                    "order_index": len(chunks),
                    "chapter": strip_numbering(current["chapter"]),
                    "section": strip_numbering(current["section"]),
                    "page_start": current["page_start"],
                    "page_end": current["page_end"],
                    "text": text,
                    "meta": {"heading_path": current["heading_path"]},
                }
            )
        current = None

    for block in blocks:
        if block.type == "heading":
            level = block.level or 2
            while stack and stack[-1]["level"] >= level:
                stack.pop()
            stack.append({"level": level, "text": block.text})
            if level >= 2:
                flush()
                start_current(block.text, block.page)
            else:
                flush()
            continue

        if current is None:
            # 标题之前或 h1 后的引言内容
            start_current("", block.page)
        text = block.text if block.type != "heading" else strip_markdown(block.text)
        current["lines"].append(text)
        current["page_start"] = min(current["page_start"], block.page)
        current["page_end"] = max(current["page_end"], block.page)

        if current["lines"] and len("\n".join(current["lines"])) > max_chars:
            heading = current["heading_path"]
            pages = (current["page_start"], current["page_end"])
            # 续块保留同一章节上下文
            flush()
            current = {
                "chapter": chapter_title(),
                "section": section_title(),
                "heading_path": heading,
                "lines": [],
                "page_start": pages[0],
                "page_end": pages[1],
            }
    flush()
    return chunks
