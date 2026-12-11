"""
GDPR structural parser — Block 1.

Input:  EUR-Lex HTML of Regulation (EU) 2016/679 (CELEX 32016R0679).
Output: gdpr.json — chapters, sections, articles, recitals, cross-references.

No LLM. Structure comes from EUR-Lex's semantic ids (art_N, rct_N, cpt_ROMAN);
cross-references come from regex over article text.

Run:  python -m gdpr_graphrag.parse_gdpr
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections import Counter

from bs4 import BeautifulSoup

from gdpr_graphrag.settings import (
    CORPUS_JSON,
    EXPECTED_ARTICLES,
    EXPECTED_CHAPTERS,
    EXPECTED_RECITALS,
    PARSE_REPORT,
    SOURCE_HTML,
    SOURCE_LABEL,
)

ROMAN = {
    "I": 1, "II": 2, "III": 3, "IV": 4, "V": 5, "VI": 6,
    "VII": 7, "VIII": 8, "IX": 9, "X": 10, "XI": 11,
}


# --------------------------------------------------------------------------
# text normalisation
# --------------------------------------------------------------------------

def clean(text: str) -> str:
    """Normalise EUR-Lex whitespace and typography into flat, parseable text."""
    text = unicodedata.normalize("NFKC", text)      # NBSP -> space, ligatures
    text = text.replace("’", "'").replace("‘", "'")
    text = text.replace("“", '"').replace("”", '"')
    text = text.replace("‘", "'")
    text = re.sub(r"[‐-―]", "-", text)     # dash variants
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def node_text(node) -> str:
    """Text of a node with footnote markers and nested titles removed."""
    clone = BeautifulSoup(str(node), "html.parser")
    for tag in clone.select("span.oj-note-tag, .oj-note, sup"):
        tag.decompose()
    return clean(clone.get_text(" "))


# --------------------------------------------------------------------------
# cross-reference extraction
# --------------------------------------------------------------------------

# An internal reference is "Article 6", "Articles 44 to 49", "Article 6(1)(f)".
# It is NOT internal when qualified by another instrument, e.g.
# "Article 6 of Directive 95/46/EC" or "Article 288 of the Treaty".
ARTICLE_REF = re.compile(
    r"\bArticles?\s+"
    r"(\d{1,3}(?:\s*\([^)]{1,12}\))*"
    r"(?:\s*(?:,|;|\band\b|\bor\b|\bto\b)\s*\d{1,3}(?:\s*\([^)]{1,12}\))*)*)",
    re.IGNORECASE,
)

CHAPTER_REF = re.compile(r"\bChapter\s+([IVX]{1,5})\b")

# Qualifiers that mark the reference as pointing OUTSIDE this Regulation.
#
# Two formats escaped an earlier, stricter version of this pattern and put four wrong
# edges in the graph (Art.2 -> 12/13/14/15, from "Articles 12 to 15 of that Directive"):
#   - a treaty acronym with no preposition at all: "Article 16(2) TFEU mandates"
#   - a determiner between the preposition and the instrument: "of that Directive",
#     "of the Annex to Recommendation"
# Bare "Regulation" is deliberately absent from the instrument list: "of this Regulation"
# is an internal reference and must survive.
# ponytail: the qualifier only inspects the tail of ONE reference, so a coordinated list
# where only the last member is qualified still slips through — Recital 106's
# "Article 25(6) or Article 26(4) of Directive 95/46/EC" leaves 25(6) looking internal.
# One survivor, in a relation that is not loaded into the graph. Widen to look past
# sibling references only if a similar case ever reaches the REFERENCES edges.
EXTERNAL_QUALIFIER = re.compile(
    r"^\s*(?:,\s*)?(?:and\s+)?"
    r"(?:"
    r"(?:of|in|to)\s+(?:the\s+|that\s+|said\s+|Annex\s+to\s+)*"
    r"(?:"
    r"Directive|Decision|Council\s+Regulation|Commission\s+Regulation|"
    r"Regulation\s*\((?:EC|EEC|Euratom)\)|"
    r"Regulation\s*\(EU\)\s*(?:No\s*)?(?!2016/679)\d|"
    r"Treaty|TFEU|TEU|Charter|Annex|Recommendation|"
    r"Staff\s+Regulations|Rules\s+of\s+Procedure|"
    r"Protocol|Convention|Agreement"
    r")"
    r"|\s*(?:TFEU|TEU)\b"
    r")",
    re.IGNORECASE,
)

NUM_WITH_PARTS = re.compile(r"(\d{1,3})((?:\s*\([^)]{1,12}\))*)")


def expand_article_list(chunk: str) -> list[tuple[int, str]]:
    """
    'A 44 to 49'  -> 44..49
    'A 33 and 34' -> 33, 34
    'A 6(1)(f)'   -> 6 with locator '(1)(f)'
    Returns (article_number, locator) pairs.
    """
    out: list[tuple[int, str]] = []
    tokens = NUM_WITH_PARTS.findall(chunk)
    if not tokens:
        return out

    nums = [(int(n), re.sub(r"\s+", "", parts)) for n, parts in tokens]

    # Expand "to" ranges using the connector text between numbers.
    connectors = re.split(r"\d{1,3}(?:\s*\([^)]{1,12}\))*", chunk)[1:-1]
    expanded: list[tuple[int, str]] = [nums[0]]
    for idx, conn in enumerate(connectors):
        nxt = nums[idx + 1]
        if re.search(r"\bto\b", conn, re.IGNORECASE):
            prev = expanded[-1][0]
            if nxt[0] > prev and nxt[0] - prev <= 60:
                expanded.extend((n, "") for n in range(prev + 1, nxt[0]))
        expanded.append(nxt)

    seen: set[tuple[int, str]] = set()
    for n, loc in expanded:
        if 1 <= n <= 99 and (n, loc) not in seen:
            seen.add((n, loc))
            out.append((n, loc))
    return out


def extract_references(text: str, source_id: str):
    """Return (internal_refs, chapter_refs, discarded_external)."""
    internal, discarded = [], []

    for m in ARTICLE_REF.finditer(text):
        tail = text[m.end(): m.end() + 70]
        snippet = text[max(0, m.start() - 45): m.end() + 55]
        if EXTERNAL_QUALIFIER.match(tail):
            discarded.append({
                "source": source_id,
                "matched": m.group(0),
                "context": snippet,
            })
            continue
        for num, locator in expand_article_list(m.group(1)):
            internal.append({"article": num, "locator": locator, "context": snippet})

    chapters = []
    for m in CHAPTER_REF.finditer(text):
        roman = m.group(1).upper()
        if roman in ROMAN:
            chapters.append(ROMAN[roman])

    return internal, chapters, discarded


# --------------------------------------------------------------------------
# document parsing
# --------------------------------------------------------------------------

def parse(html: str) -> tuple[dict, dict]:
    soup = BeautifulSoup(html, "html.parser")

    # ---- chapters -------------------------------------------------------
    chapters = {}
    for div in soup.find_all("div", id=re.compile(r"^cpt_[IVX]+$")):
        roman = div["id"].split("_", 1)[1]
        title_el = div.find(class_="oj-ti-section-2")
        chapters[ROMAN[roman]] = {
            "number": ROMAN[roman],
            "roman": roman,
            "title": node_text(title_el) if title_el else "",
        }

    # ---- sections -------------------------------------------------------
    sections = {}
    for div in soup.find_all("div", id=re.compile(r"^cpt_[IVX]+\.sct_\d+$")):
        cpt_roman, sct = re.match(r"^cpt_([IVX]+)\.sct_(\d+)$", div["id"]).groups()
        title_el = div.find(class_="oj-ti-section-2")
        sections[div["id"]] = {
            "id": div["id"],
            "chapter": ROMAN[cpt_roman],
            "number": int(sct),
            "title": node_text(title_el) if title_el else "",
        }

    # ---- articles -------------------------------------------------------
    articles = {}
    for div in soup.find_all("div", id=re.compile(r"^art_\d+$")):
        num = int(div["id"].split("_", 1)[1])

        title_el = div.find(class_="oj-sti-art")
        title = node_text(title_el) if title_el else ""

        # locate ancestors for chapter / section
        chapter_no, section_id = None, None
        for parent in div.parents:
            pid = parent.get("id") if hasattr(parent, "get") else None
            if not pid:
                continue
            if section_id is None and re.match(r"^cpt_[IVX]+\.sct_\d+$", pid):
                section_id = pid
            m = re.match(r"^cpt_([IVX]+)$", pid)
            if m and chapter_no is None:
                chapter_no = ROMAN[m.group(1)]

        # body text: everything except the "Article N" line and its title block
        body = BeautifulSoup(str(div), "html.parser")
        for tag in body.select("p.oj-ti-art, div.eli-title"):
            tag.decompose()
        text = node_text(body)

        # numbered paragraphs carry ids like 006.001
        paragraphs = []
        for p in div.find_all("div", id=re.compile(r"^\d{3}\.\d{3}$")):
            pnum = int(p["id"].split(".")[1])
            paragraphs.append({"number": pnum, "text": node_text(p)})

        articles[num] = {
            "number": num,
            "title": title,
            "chapter": chapter_no,
            "section": section_id,
            "text": text,
            "paragraphs": paragraphs,
        }

    # ---- recitals -------------------------------------------------------
    recitals = {}
    for div in soup.find_all(id=re.compile(r"^rct_\d+$")):
        num = int(div["id"].split("_", 1)[1])
        text = node_text(div)
        text = re.sub(rf"^\(\s*{num}\s*\)\s*", "", text)
        recitals[num] = {"number": num, "text": text}

    # ---- relations ------------------------------------------------------
    references, chapter_refs, discarded = [], [], []

    for num, art in articles.items():
        internal, chaps, dropped = extract_references(art["text"], f"art_{num}")
        for ref in internal:
            if ref["article"] != num:
                references.append({
                    "from": num,
                    "to": ref["article"],
                    "locator": ref["locator"],
                    "context": ref["context"],
                })
        for c in chaps:
            chapter_refs.append({"from_article": num, "to_chapter": c})
        discarded.extend(dropped)

    elaborates, recital_discarded = [], []
    for num, rct in recitals.items():
        internal, _, dropped = extract_references(rct["text"], f"rct_{num}")
        for ref in internal:
            elaborates.append({
                "recital": num,
                "article": ref["article"],
                "locator": ref["locator"],
                "context": ref["context"],
            })
        recital_discarded.extend(dropped)

    doc = {
        "source": SOURCE_LABEL,
        "chapters": [chapters[k] for k in sorted(chapters)],
        "sections": [sections[k] for k in sorted(sections)],
        "articles": [articles[k] for k in sorted(articles)],
        "recitals": [recitals[k] for k in sorted(recitals)],
        "relations": {
            "references": references,
            "elaborates": elaborates,
            "article_to_chapter": chapter_refs,
        },
    }

    report = {
        "discarded_external_in_articles": discarded,
        "discarded_external_in_recitals": recital_discarded,
    }
    return doc, report


# --------------------------------------------------------------------------
# validation
# --------------------------------------------------------------------------

def validate(doc: dict, report: dict) -> dict:
    articles = {a["number"]: a for a in doc["articles"]}
    recitals = {r["number"] for r in doc["recitals"]}
    refs = doc["relations"]["references"]

    checks = {
        "articles_count": (len(doc["articles"]), EXPECTED_ARTICLES),
        "recitals_count": (len(doc["recitals"]), EXPECTED_RECITALS),
        "chapters_count": (len(doc["chapters"]), EXPECTED_CHAPTERS),
    }

    missing_articles = sorted(set(range(1, EXPECTED_ARTICLES + 1)) - set(articles))
    missing_recitals = sorted(set(range(1, EXPECTED_RECITALS + 1)) - recitals)

    dangling = sorted({r["to"] for r in refs if r["to"] not in articles})
    empty_text = sorted(n for n, a in articles.items() if len(a["text"]) < 40)
    no_title = sorted(n for n, a in articles.items() if not a["title"])
    no_chapter = sorted(n for n, a in articles.items() if a["chapter"] is None)

    incoming = Counter(r["to"] for r in refs)
    outgoing = Counter(r["from"] for r in refs)
    isolated = sorted(n for n in articles if not incoming[n] and not outgoing[n])

    return {
        "counts": {k: {"got": g, "expected": e, "ok": g == e}
                   for k, (g, e) in checks.items()},
        "missing_articles": missing_articles,
        "missing_recitals": missing_recitals,
        "articles_with_no_title": no_title,
        "articles_with_empty_text": empty_text,
        "articles_with_no_chapter": no_chapter,
        "dangling_references": dangling,
        "isolated_articles": isolated,
        "edges": {
            "references": len(refs),
            "unique_reference_pairs": len({(r["from"], r["to"]) for r in refs}),
            "elaborates": len(doc["relations"]["elaborates"]),
            "article_to_chapter": len(doc["relations"]["article_to_chapter"]),
        },
        "discarded_external": {
            "in_articles": len(report["discarded_external_in_articles"]),
            "in_recitals": len(report["discarded_external_in_recitals"]),
        },
        "most_referenced": incoming.most_common(10),
        "recitals_with_article_link": len({e["recital"] for e in doc["relations"]["elaborates"]}),
    }


def main() -> None:
    html = SOURCE_HTML.read_text(encoding="utf-8", errors="replace")
    doc, report = parse(html)
    summary = validate(doc, report)

    CORPUS_JSON.parent.mkdir(parents=True, exist_ok=True)
    CORPUS_JSON.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    report["validation"] = summary
    PARSE_REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
