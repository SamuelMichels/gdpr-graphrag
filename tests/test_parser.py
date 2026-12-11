"""
Tests for the structural parser.

These are not decorative. The whole project rests on the claim that the GDPR's
cross-reference graph can be extracted deterministically, so the parser's output
is checked against the regulation's known shape and against the specific failure
mode that would quietly corrupt the graph: treating a reference to another legal
instrument as an internal edge.
"""

from __future__ import annotations

import json

import pytest

from gdpr_graphrag.parse_gdpr import extract_references, parse, validate
from gdpr_graphrag.settings import (
    CORPUS_JSON,
    EXPECTED_ARTICLES,
    EXPECTED_CHAPTERS,
    EXPECTED_RECITALS,
    PARSE_REPORT,
    SOURCE_HTML,
)


@pytest.fixture(scope="module")
def parsed():
    """(doc, report, summary) — from the raw HTML when present, else from the committed corpus.

    Two different guarantees, deliberately:
      - HTML present  -> checks THE PARSER: does parsing the source produce the right shape?
      - HTML absent   -> checks THE PUBLISHED ARTEFACT: does the committed gdpr.json still
                         hold 99/173/11, no gaps, no dangling edges?

    The second is what makes `make test` meaningful in a fresh clone, where data/raw/ is
    empty by design. Without it, these six tests skip and pytest still exits 0 — green,
    and verifying nothing.

    validate() needs only `doc` plus two lists from `report`
    (discarded_external_in_{articles,recitals}); both committed artefacts carry them.
    """
    if SOURCE_HTML.exists():
        doc, report = parse(SOURCE_HTML.read_text(encoding="utf-8", errors="replace"))
    elif CORPUS_JSON.exists() and PARSE_REPORT.exists():
        doc = json.loads(CORPUS_JSON.read_text(encoding="utf-8"))
        report = json.loads(PARSE_REPORT.read_text(encoding="utf-8"))
    else:
        pytest.skip(f"no corpus — run `make fetch && make data` ({SOURCE_HTML})")

    # Recomputed, never read from report["validation"]: a stale summary committed next to a
    # corrupted corpus would assert itself green.
    return doc, report, validate(doc, report)


# --------------------------------------------------------------------------
# structure
# --------------------------------------------------------------------------

def test_counts_match_the_regulation(parsed):
    _, _, summary = parsed
    assert summary["counts"]["articles_count"]["got"] == EXPECTED_ARTICLES
    assert summary["counts"]["recitals_count"]["got"] == EXPECTED_RECITALS
    assert summary["counts"]["chapters_count"]["got"] == EXPECTED_CHAPTERS


def test_no_gaps_in_numbering(parsed):
    _, _, summary = parsed
    assert summary["missing_articles"] == []
    assert summary["missing_recitals"] == []


def test_every_article_has_title_chapter_and_text(parsed):
    _, _, summary = parsed
    assert summary["articles_with_no_title"] == []
    assert summary["articles_with_no_chapter"] == []
    assert summary["articles_with_empty_text"] == []


def test_known_article_is_parsed_correctly(parsed):
    doc, _, _ = parsed
    art17 = next(a for a in doc["articles"] if a["number"] == 17)
    assert "erasure" in art17["title"].lower()
    assert art17["chapter"] == 3
    assert len(art17["paragraphs"]) == 3


# --------------------------------------------------------------------------
# graph integrity
# --------------------------------------------------------------------------

def test_no_reference_points_outside_the_regulation(parsed):
    _, _, summary = parsed
    assert summary["dangling_references"] == []


def test_graph_is_not_trivially_small(parsed):
    _, _, summary = parsed
    assert summary["edges"]["references"] > 300
    assert summary["edges"]["unique_reference_pairs"] > 200


# --------------------------------------------------------------------------
# the failure mode that matters: external instruments must not become edges
# --------------------------------------------------------------------------

@pytest.mark.parametrize(
    "text",
    [
        "adopted on the basis of Article 25(6) of Directive 95/46/EC shall remain in force",
        "Article 5 of Regulation (EU) No 182/2011 shall apply",
        "as defined in point (b) of Article 1(1) of Directive (EU) 2015/1535",
        "under the conditions provided for in Article 263 of the Treaty",
        # No preposition before the treaty acronym — the qualifier has to match it bare.
        "Article 16(2) TFEU mandates the European Parliament and the Council to lay down",
        "the status of churches, as recognised in Article 17 TFEU.",
        # A determiner sits between the preposition and the instrument.
        "the liability rules of intermediary service providers in Articles 12 to 15 of that Directive",
        "small and medium-sized enterprises should draw from Article 2 of the Annex to Recommendation",
    ],
)
def test_external_references_are_discarded(text):
    internal, _, discarded = extract_references(text, "test")
    assert internal == []
    assert len(discarded) == 1


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("in accordance with Article 6", {6}),
        ("pursuant to Article 6(1), point (f)", {6}),
        ("referred to in Articles 33 and 34", {33, 34}),
        ("set out in Articles 44 to 49", {44, 45, 46, 47, 48, 49}),
    ],
)
def test_internal_references_are_kept_and_ranges_expanded(text, expected):
    internal, _, discarded = extract_references(text, "test")
    assert {ref["article"] for ref in internal} == expected
    assert discarded == []


def test_chapter_references_are_detected():
    _, chapters, _ = extract_references("the safeguards referred to in Chapter V", "test")
    assert chapters == [5]


# --------------------------------------------------------------------------
# output contract
# --------------------------------------------------------------------------

def test_output_is_json_serialisable(parsed):
    doc, _, _ = parsed
    payload = json.dumps(doc, ensure_ascii=False)
    assert len(payload) > 100_000
