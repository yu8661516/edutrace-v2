"""通用文本/向量/相似度工具函数（不依赖任何具体学科）。"""
from __future__ import annotations

import hashlib
import math
import re
import unicodedata
from difflib import SequenceMatcher
from typing import Iterable, List, Sequence


def nfkc(text: str) -> str:
    return unicodedata.normalize("NFKC", text or "")


def strip_markdown(text: str) -> str:
    text = nfkc(text or "")
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    text = text.replace("**", "").replace("__", "").replace("`", "")
    text = re.sub(r"^\s{0,3}#{1,6}\s*", "", text)
    text = re.sub(r"^\s*[-*+]\s+", "", text)
    return re.sub(r"\s+", " ", text).strip()


def strip_numbering(text: str) -> str:
    text = nfkc(text or "").strip()
    text = re.sub(r"^第[一二三四五六七八九十百0-9]+[章节讲部分]\s*", "", text)
    text = re.sub(r"^\d+(?:\.\d+)*[\s、.．:：]*", "", text)
    text = re.sub(r"^[一二三四五六七八九十]+[、.．]\s*", "", text)
    return text.strip()


def split_heading_aliases(title: str):
    """将标题拆成 (主名称, 别名列表)。如 '1.2 线性表（Linear List）' -> ('线性表', ['Linear List'])。"""
    raw = strip_numbering(strip_markdown(title))
    aliases: List[str] = []
    base = raw
    m = re.match(r"^(.*?)[（(]([^（）()]+)[）)]\s*$", raw)
    if m and len(m.group(1).strip()) >= 1:
        base = m.group(1).strip()
        for part in re.split(r"[、,，/;；]", m.group(2)):
            part = part.strip()
            if part:
                aliases.append(part)
    return base or raw, dedupe_keep_order(aliases)


def normalize_name(text: str) -> str:
    text = nfkc(text or "").lower()
    text = re.sub(r"[\s\u3000]+", "", text)
    text = re.sub(r"[，。；：、（）()\[\]【】《》“”\"'‘’·\-—_/\\]", "", text)
    return text


def dedupe_keep_order(items: Iterable[str]) -> List[str]:
    seen = set()
    out: List[str] = []
    for item in items:
        if item is None:
            continue
        key = str(item).strip()
        if key and key not in seen:
            seen.add(key)
            out.append(key)
    return out


_CJK_RE = re.compile(r"[\u4e00-\u9fff]+")
_ALNUM_RE = re.compile(r"[a-zA-Z][a-zA-Z0-9_+#.-]*|\d+(?:\.\d+)?")

STOPWORDS = {
    "的", "了", "和", "与", "及", "或", "在", "是", "为", "对", "中", "有", "以及", "进行", "能够",
    "通过", "一个", "一种", "可以", "需要", "掌握", "学习", "理解", "了解", "系统", "课程", "知识",
    "内容", "教材", "全部", "基础", "应用", "分析", "the", "and", "of", "to", "in", "a", "an", "is",
    "for", "on", "with", "as", "by", "this", "that",
}


def tokenize(text: str, keep_stopwords: bool = False) -> List[str]:
    """英文按词、中文按字符二元组切分（无需中文分词器）。"""
    text = nfkc(text or "").lower()
    tokens: List[str] = []
    for m in _ALNUM_RE.findall(text):
        if keep_stopwords or m not in STOPWORDS:
            tokens.append(m)
    for run in _CJK_RE.findall(text):
        if len(run) == 1:
            toks = [run]
        else:
            toks = [run[i : i + 2] for i in range(len(run) - 1)]
        if keep_stopwords:
            tokens.extend(toks)
        else:
            tokens.extend(
                t
                for t in toks
                if t not in STOPWORDS and (len(t) < 2 or (t[0] not in STOPWORDS and t[1] not in STOPWORDS))
            )
    return tokens


def token_set(text: str) -> set:
    return set(tokenize(text))


def jaccard(a: Iterable[str], b: Iterable[str]) -> float:
    sa, sb = set(a), set(b)
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


def hashed_embedding(text: str, dim: int = 256) -> List[float]:
    """轻量离线向量：字符/词哈希到固定维度。真实语义检索可替换为 BGE / pgvector。"""
    vec = [0.0] * dim
    for tok in tokenize(text, keep_stopwords=True):
        h = hashlib.blake2b(tok.encode("utf-8"), digest_size=8).digest()
        val = int.from_bytes(h, "big")
        idx = val % dim
        sign = 1.0 if (val >> 8) & 1 else -1.0
        vec[idx] += sign
    norm = math.sqrt(sum(v * v for v in vec))
    if norm > 0:
        vec = [v / norm for v in vec]
    return [round(v, 5) for v in vec]


def cosine(a: Sequence[float], b: Sequence[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0 or nb == 0:
        return 0.0
    return max(-1.0, min(1.0, dot / (na * nb)))


def name_similarity(a: str, b: str) -> float:
    a, b = normalize_name(a), normalize_name(b)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    matcher = SequenceMatcher(None, a, b)
    ratio = matcher.ratio()
    common = len(set(a) & set(b))
    overlap = common / max(1, min(len(set(a)), len(set(b))))
    return max(ratio, 0.55 * overlap + 0.45 * ratio)


def keyword_overlap(query: str, text: str) -> float:
    qt = token_set(query)
    if not qt:
        return 0.0
    tt = token_set(text)
    return len(qt & tt) / len(qt)


def split_list(text: str) -> List[str]:
    text = nfkc(text or "").strip()
    parts = re.split(r"[、,，;；/\n]+", text)
    out = []
    for part in parts:
        part = re.sub(r"[（(][^）)]*[）)]", "", part).strip(" ：:。.")
        if part and part not in {"无", "暂无", "none", "None", "-"}:
            out.append(part)
    return dedupe_keep_order(out)


def split_sentences(text: str) -> List[str]:
    text = nfkc(text or "").replace("\n", "。")
    parts = re.split(r"(?<=[。！？!?；;])\s*", text)
    return [p.strip() for p in parts if p and p.strip()]


def shorten(text: str, limit: int = 120) -> str:
    text = re.sub(r"\s+", " ", (text or "")).strip()
    if len(text) <= limit:
        return text
    return text[: max(1, limit - 1)].rstrip() + "…"


def clamp(v: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, v))


def clean_term(text: str) -> str:
    return strip_markdown(text).strip(" ：:。.,，;；")


def as_list(value) -> List:
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return list(value)
    return [value]


def truncate_words(text: str, limit: int = 80) -> str:
    text = strip_markdown(text)
    return shorten(text, limit)
