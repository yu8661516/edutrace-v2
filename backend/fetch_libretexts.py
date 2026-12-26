"""从 LibreTexts（CC BY-NC-SA 4.0）抓取公开经济学教材章节并转换为纯文本，用于多教材融合验证。

用法：
    python backend/fetch_libretexts.py --out backend/eval_materials/libretexts_curtis-irvine_micro_ch1-2.txt

来源：Principles of Microeconomics (Curtis and Irvine)，LibreTexts Social Sci（Lyryx 开源教材），
      https://socialsci.libretexts.org/Bookshelves/Economics/Microeconomics/Principles_of_Microeconomics_(Curtis_and_Irvine)
"""
from __future__ import annotations

import argparse
import html as html_lib
import json
import re
import subprocess
from pathlib import Path

UNIT_URL = (
    "https://socialsci.libretexts.org/Bookshelves/Economics/Microeconomics/"
    "Principles_of_Microeconomics_(Curtis_and_Irvine)/01%3A_The_Building_Blocks"
)


def curl_text(url: str, timeout: int = 90) -> str:
    proc = subprocess.run(["curl.exe", "-s", "-L", "-m", str(timeout), url], capture_output=True)
    return proc.stdout.decode("utf-8", errors="ignore")


def extract_blocks(src: str):
    s = re.sub(r"(?is)<(script|style|noscript|svg|head)[^>]*>.*?</\1>", " ", src)
    s = re.sub(r"(?is)<(nav|header|footer|aside)[^>]*>.*?</\1>", " ", s)
    s = re.sub(r"(?is)<!--.*?-->", " ", s)
    blocks = re.findall(r"(?is)<(h[1-4]|p|li|tr|figcaption|blockquote)[^>]*>(.*?)</\1>", s)
    out = []
    for tag, inner in blocks:
        t = re.sub(r"(?s)<[^>]+>", " ", inner)
        t = html_lib.unescape(re.sub(r"\s+", " ", t)).strip()
        if not t or t.lower().startswith("this action is not available"):
            continue
        if tag == "li":
            t = "- " + t
        out.append(t)
    return out


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", required=True)
    parser.add_argument("--chapters", default="1,2")
    args = parser.parse_args()
    chapters = {int(x) for x in args.chapters.split(",") if x.strip()}
    unit_html = curl_text(UNIT_URL)
    links = re.findall(r'<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', unit_html, re.S)
    seen = set()
    selected = []
    for href, text in links:
        t = html_lib.unescape(re.sub(r"<[^>]+>", " ", text))
        t = re.sub(r"\s+", " ", t).strip()
        m = re.match(r"^(\d+)\.(\d+):\s*(.+)$", t)
        if not m or href in seen:
            continue
        ch, sec, title = int(m.group(1)), int(m.group(2)), m.group(3).strip()
        if ch not in chapters:
            continue
        if re.search(r"(Key Terms|Exercises|New Page|Conclusion)", title, re.I):
            continue
        seen.add(href)
        selected.append({"chapter": ch, "section": sec, "label": f"{ch}.{sec}", "title": title, "href": href})

    lines = [
        "Principles of Microeconomics (Curtis and Irvine)（LibreTexts / Lyryx，CC BY-NC-SA 4.0；抓取自 socialsci.libretexts.org，仅用于教学研究验证）",
        "",
    ]
    pages_meta = []
    for item in selected:
        blocks = extract_blocks(curl_text(item["href"]))
        lines.append(f"{item['label']} {item['title']}")
        lines.append("")
        for b in blocks:
            if len(b) >= 2:
                lines.append(b)
                lines.append("")
        pages_meta.append({**item, "blocks": len(blocks), "chars": sum(len(b) for b in blocks)})
        print(f"  fetched {item['label']} {item['title']} ({sum(len(b) for b in blocks)} chars, {len(blocks)} blocks)", flush=True)
    text = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip() + "\n"
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    Path(str(out) + ".meta.json").write_text(
        json.dumps(
            {
                "source": "LibreTexts: Principles of Microeconomics (Curtis and Irvine)",
                "license": "CC BY-NC-SA 4.0",
                "unit_url": UNIT_URL,
                "pages": pages_meta,
                "chars": len(text),
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"written {out} ({len(text)} chars, {len(text.splitlines())} lines)")


if __name__ == "__main__":
    main()
