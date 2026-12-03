"""MODULE 3: dynamic source router + MODULE 2: deterministic query variants.

Routing maps a domain (explicit or keyword-detected) to a provider set and
SearXNG category. Query expansion here only produces deterministic,
low-risk variants; the agent adds semantic variants on top.
"""

from __future__ import annotations

import re

DOMAIN_PROVIDERS: dict[str, list[str]] = {
    "bio":      ["pubmed", "europepmc", "openalex", "semanticscholar", "arxiv"],
    "cs":       ["arxiv", "semanticscholar", "openalex", "searxng"],
    "math":     ["arxiv", "openalex", "crossref", "searxng"],
    "physics":  ["arxiv", "openalex", "crossref", "searxng"],
    "chem":     ["crossref", "openalex", "pubmed", "searxng"],
    "med":      ["pubmed", "europepmc", "openalex", "searxng"],
    "zh":       ["searxng", "openalex", "crossref"],
    "se":       ["searxng"],
    "news":     ["searxng"],
    # Books: edition/ISBN/lending-rights discovery. Kept out of the general
    # fan-out because the bridge costs seconds, not milliseconds, and because
    # paper providers answer book queries with unrelated literature (a query
    # for the novel Fusang returns high-energy physics papers).
    "books":    ["uei_books", "searxng"],
    "general":  ["searxng", "openalex", "crossref", "semanticscholar", "arxiv"],
}
# anysearch is available via explicit --providers anysearch (its CLI output is
# text, ~10s per call), but kept out of default fan-out sets.

_SEARXNG_CATEGORY = {
    "news": "news",
    "zh": "general",
    "bio": "general,science",
    "med": "general,science",
    "cs": "general,science,it",
    "math": "general,science",
    "physics": "general,science",
    "chem": "general,science",
}

_KEYWORDS = (
    ("bio", ("protein", "gene", "genome", "cell", "bacteria", "enzyme", "rna", "dna",
             "蛋白质", "基因", "细胞", "酶", "分子生物")),
    ("med", ("patient", "clinical", "disease", "treatment", "trial", "covid", "cancer",
             "临床", "疾病", "治疗", "病例")),
    ("cs", ("machine learning", "neural", "deep learning", "algorithm", "transformer",
            "llm", "computer", "software", "深度学习", "神经网络", "算法", "机器学习")),
    ("math", ("theorem", "proof", "topology", "algebra", "geometry", "number theory",
              "定理", "证明", "代数", "几何")),
    ("physics", ("quantum", "particle", "relativity", "condensed matter", "photon",
                 "量子", "粒子", "相对论", "凝聚态")),
    ("chem", ("molecule", "chemical", "catalyst", "synthesis", "polymer",
              "化学", "分子", "催化", "合成")),
    ("news", ("news", "latest", "2026", "breaking", "today", "新闻", "最新", "今日", "刚刚")),
    ("se", ("github", "stackoverflow", "api reference", "sdk", "library", "npm", "pypi",
            "代码", "文档", "框架")),
    ("books", ("book", "novel", "isbn", "edition", "translator", "paperback", "hardcover",
               "e-book", "ebook", "audiobook", "图书", "小说", "电子书", "版本", "译本",
               "作者", "出版社", "全集", "文集")),
)

# An ISBN in the query is an unambiguous books signal, stronger than any
# keyword: nobody searches for an ISBN to find a paper about it.
_ISBN_RE = re.compile(r"\b(?:97[89]\d{10}|\d{9}[\dXx])\b")

# "Author Title" is the single most common way people ask for a book, and it
# usually contains no book keyword at all ("扶桑 严歌苓", "Fusang Yan Geling").
# Detecting it structurally keeps us from adding author names to _KEYWORDS,
# which would misfire on paper queries that mention a researcher.
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")
# Domains whose vocabulary is strong enough that a 2-token CJK query naming a
# topic should not be stolen by the books heuristic.
_ACADEMIC_DOMAINS = ("bio", "med", "cs", "math", "physics", "chem")


def _looks_like_book_request(query: str) -> bool:
    """True for a short, non-academic CJK query with no search operators."""
    text = query.strip()
    if not text or len(text) > 40 or not _CJK_RE.search(text):
        return False
    if any(op in text for op in ('"', "site:", "http", "?", "(", ")")):
        return False
    tokens = [t for t in re.split(r"[\s,，、;；/]+", text) if t]
    # Two or three short tokens: the shape of "title author" / "author title".
    if not 2 <= len(tokens) <= 3:
        return False
    return all(len(t) <= 12 for t in tokens)


def detect_domain(query: str) -> str:
    low = query.lower()
    if _ISBN_RE.search(query.replace("-", "").replace(" ", "")):
        return "books"
    for domain, words in _KEYWORDS:
        for w in words:
            if w in low:
                return domain
    # Only reached when no keyword matched at all, so no academic term is
    # present; the shape check alone decides.
    if _looks_like_book_request(query):
        return "books"
    return "general"


def route(query: str, domain: str = "auto", providers: list[str] | None = None) -> dict:
    dom = detect_domain(query) if domain in ("auto", "", None) else domain
    if dom not in DOMAIN_PROVIDERS:
        dom = "general"
    plist = providers if providers else list(DOMAIN_PROVIDERS[dom])
    opts = {}
    if dom in _SEARXNG_CATEGORY:
        opts["searxng"] = {"category": _SEARXNG_CATEGORY[dom]}
    return {"domain": dom, "providers": plist, "provider_opts": opts}


def expand_query(query: str, domain: str = "auto") -> list[str]:
    """Deterministic variants; duplicates removed, original kept first."""
    dom = detect_domain(query) if domain in ("auto", "", None) else domain
    variants = [query]
    if dom in ("cs", "math", "physics"):
        variants += ["site:arxiv.org " + query, query + " survey", query + " benchmark"]
    if dom == "bio":
        variants += ["site:pubmed.ncbi.nlm.nih.gov " + query, query + " review"]
    if dom == "se":
        variants += ["site:github.com " + query, "site:stackoverflow.com " + query,
                     query + " documentation"]
    if dom == "news":
        variants += [query + " 2026"]
    if dom == "books":
        # Aimed at lawful access surfaces, not at file downloads.
        variants += [query + " ISBN", query + " edition", query + " ebook"]
    seen, out = set(), []
    for v in variants:
        key = v.strip()
        if key and key not in seen:
            seen.add(key)
            out.append(key)
    return out
