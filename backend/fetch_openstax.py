"""从 OpenStax（CC BY 4.0）抓取真实教材章节并转换为纯文本，用于真实教材验证。

用法：
    python backend/fetch_openstax.py principles-economics-2e 1 2 --out backend/eval_materials/openstax_principles-economics-2e_ch1-2.txt

说明：
- 数据来源：https://openstax.org/details/books/{slug}（OpenStax，CC BY 4.0）
- 抓取页面目录与每节内容（OpenStax 公开 content API），转换为不含任何「定义：/先修知识：」标记的自然教材文本；
- 仅用于教学研究中的真实文本验证，版权归 OpenStax 及原作者所有（署名见生成的 README）。
"""
from __future__ import annotations

import argparse
import html as html_lib
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MATERIAL_DIR = ROOT / "eval_materials"


def curl_text(url: str, timeout: int = 90) -> str:
    proc = subprocess.run(["curl.exe", "-s", "-L", "-m", str(timeout), url], capture_output=True)
    return proc.stdout.decode("utf-8", errors="ignore")


def strip_tags(text: str) -> str:
    text = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", text)
    text = re.sub(r"(?s)<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", html_lib.unescape(text)).strip()


_BLOCK_TAGS = {"p", "h1", "h2", "h3", "h4", "li", "tr", "figcaption", "blockquote"}
_SKIP_TAGS = {"script", "style", "head", "sup", "figure", "img", "svg"}


def html_to_lines(fragment: str):
    """粗粒度 HTML → 行列表：保留段落/列表/标题/表格行，跳过图片与脚注。"""
    lines = []
    buf = []
    skip_depth = 0
    block_stack = []
    token_re = re.compile(r"(?s)<[^>]+>|[^<]+")
    for tok in token_re.findall(fragment):
        if tok.startswith("<"):
            m = re.match(r"</?([a-zA-Z0-9]+)", tok)
            tag = (m.group(1).lower() if m else "")
            closing = tok.startswith("</")
            self_closing = tok.rstrip().endswith("/>")
            if tag in _SKIP_TAGS:
                if not closing and not self_closing:
                    skip_depth += 1
                elif closing and skip_depth > 0:
                    skip_depth -= 1
                continue
            if skip_depth > 0:
                continue
            if tag in _BLOCK_TAGS:
                if not closing:
                    block_stack.append(tag)
                elif block_stack and block_stack[-1] == tag:
                    block_stack.pop()
        else:
            if skip_depth > 0:
                continue
            text = re.sub(r"\s+", " ", html_lib.unescape(tok))
            if not text.strip():
                continue
            buf.append(text.strip())
    raw = "".join(buf)
    # 用行内标记分段（解析器无法获得闭合时机，这里用块级标签扫描再切一次）
    return raw


def fragment_to_chunks(fragment: str):
    """按块级标签切分文本，保留段落结构。"""
    out = []

    def flush(container):
        raw = "".join(container)
        raw = re.sub(r"\s+", " ", raw).strip()
        if raw:
            out.append(raw)

    buf = []
    skip_depth = 0
    for tok in re.findall(r"(?s)<[^>]+>|[^<]+", fragment):
        if tok.startswith("<"):
            m = re.match(r"</?([a-zA-Z0-9]+)", tok)
            tag = (m.group(1).lower() if m else "")
            closing = tok.startswith("</")
            self_closing = tok.rstrip().endswith("/>")
            if tag in _SKIP_TAGS:
                if not closing and not self_closing:
                    skip_depth += 1
                elif closing and skip_depth > 0:
                    skip_depth -= 1
                continue
            if skip_depth > 0:
                continue
            if tag == "br":
                buf.append(" ")
                continue
            if tag in _BLOCK_TAGS:
                if closing or self_closing or tag in {"p", "li", "tr", "h1", "h2", "h3", "h4", "figcaption", "blockquote"}:
                    flush(buf)
                    buf = []
                continue
        else:
            if skip_depth > 0:
                continue
            text = html_lib.unescape(tok)
            buf.append(text)
    flush(buf)
    # 合并过短的碎片（例如行内加粗导致的片段）
    merged = []
    for piece in out:
        piece = re.sub(r"\s+", " ", piece).strip()
        if not piece:
            continue
        if merged and len(piece) <= 2:
            merged[-1] = merged[-1] + piece
        else:
            merged.append(piece)
    return merged


def fetch_book_chapters(slug: str, chapters):
    landing = curl_text(f"https://openstax.org/books/{slug}/pages/1-introduction")
    marker = "window.__PRELOADED_STATE__ = "
    i = landing.find(marker)
    j = landing.find("</script>", i)
    if i < 0 or j < 0:
        raise RuntimeError(f"no preloaded state for {slug}")
    state = json.loads(landing[i + len(marker): j].strip().rstrip(";"))
    book = state["content"]["book"]
    archive = book["loadOptions"]["booksConfig"]["archiveUrl"].rstrip("/")
    version = book["version"]
    tree = book["tree"]["contents"]
    selected = []
    ch_index = 0
    for node in tree:
        children = node.get("contents") or []
        if not children:
            continue
        ch_index += 1
        if ch_index not in chapters:
            continue
        title = strip_tags(node.get("title") or "")
        pages = []
        for child in children:
            raw_id = child.get("id") or ""
            page_id = raw_id.split("@")[0]
            pages.append(
                {
                    "slug": child.get("slug"),
                    "title": strip_tags(child.get("title") or ""),
                    "raw_title": child.get("title") or "",
                    "page_id": page_id,
                    "is_section": bool(re.match(r"^\d+\.\d+", strip_tags(child.get("title") or ""))),
                }
            )
        selected.append({"number": ch_index, "title": title, "pages": pages})
    base = f"https://openstax.org{archive}/contents/{book['id']}@{version}"
    result = {"slug": slug, "title": book["title"], "book_id": book["id"], "version": version, "archive": archive, "license": book.get("license"), "chapters": []}
    for ch in selected:
        pages_out = []
        for p in ch["pages"]:
            url = f"{base}:{p['page_id']}.json"
            raw = curl_text(url)
            try:
                data = json.loads(raw)
            except Exception as exc:  # noqa: BLE001
                print(f"  skip {p['slug']} ({type(exc).__name__})", file=sys.stderr)
                continue
            pages_out.append({**p, "url": url, "title": data.get("title") or p["title"], "content": data.get("content") or ""})
            print(f"  fetched {p['slug']} ({len(data.get('content') or '')} chars)", flush=True)
        result["chapters"].append({**ch, "pages": pages_out})
    return result


def clean_page_title(title: str) -> str:
    title = re.sub(r"\s+", " ", title or "").strip()
    return re.sub(r"^\d+(?:\.\d+)?\s*", "", title).strip()


def render_text(book: dict) -> str:
    lines = []
    lines.append(f"{book['title']}（OpenStax，CC BY 4.0；内容抓取自 openstax.org，仅用于教学研究验证）")
    for ch in book["chapters"]:
        ch_title = clean_page_title(ch["title"])
        lines.append("")
        lines.append(f"Chapter {ch['number']} {ch_title}")
        for page in ch["pages"]:
            if not page["is_section"]:
                continue  # 跳过 Introduction / Key Terms / 习题等非正文页
            title = clean_page_title(page["title"])
            norm_title = re.sub(r"[^a-z0-9]+", "", title.lower())
            lines.append("")
            # 小节标题保留编号形式（如 1.1 xxx），但不重复章节编号前缀
            raw_title = re.sub(r"^\d+\.\d+\s*", "", title).strip()
            # 从原始目录标题提取 1.1 形式的编号
            m = re.search(r"(\d+\.\d+)", re.sub(r"<[^>]+>", " ", page.get("raw_title", "")))
            number_prefix = f"{m.group(1)} " if m else ""
            lines.append(f"{number_prefix}{raw_title}")
            chunks = []
            for c in fragment_to_chunks(page["content"]):
                c = re.sub(r"\s+", " ", c).strip()
                if re.search(r"(Access for free at|creativecommons\.org|OpenStax logo|This book may not be used)", c, re.I):
                    continue
                if len(c) < 3:
                    continue
                chunks.append(c)
            # 去掉正文开头的重复标题与学习目标短句（未达到正文段落长度前的短条目）
            started = False
            for c in chunks:
                key = re.sub(r"[^a-z0-9]+", "", c.lower())
                if not started:
                    if key and (key == norm_title or key.endswith(norm_title) or norm_title.endswith(key)) and len(c) < len(title) + 24:
                        continue
                    if c.lower().startswith("learning objectives") or c.lower().startswith("by the end of this section"):
                        continue
                    if len(c) < 120:
                        continue  # 学习目标条目（Discuss/Explain/Evaluate/Identify ...）
                    started = True
                lines.append(c)
                lines.append("")
    text = "\n".join(lines)
    text = re.sub(r"\n{3,}", "\n\n", text).strip() + "\n"
    return text


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("slug")
    parser.add_argument("chapters", nargs="+", type=int)
    parser.add_argument("--out", required=True)
    parser.add_argument("--intermediate", default="")
    args = parser.parse_args()
    book = fetch_book_chapters(args.slug, set(args.chapters))
    text = render_text(book)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    meta = {
        "slug": book["slug"],
        "title": book["title"],
        "license": book["license"],
        "chapters": [
            {"number": c["number"], "title": c["title"], "pages": [{"slug": p["slug"], "title": p["title"], "url": p["url"], "chars": len(p["content"])} for p in c["pages"]]}
            for c in book["chapters"]
        ],
        "output": str(out),
        "chars": len(text),
    }
    Path(str(out) + ".meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"written {out} ({len(text)} chars, {len(text.splitlines())} lines)")


if __name__ == "__main__":
    main()
