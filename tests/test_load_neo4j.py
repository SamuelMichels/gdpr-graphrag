"""Tests for the graph loader.

Only the pure transformation is covered here — no database required. The Cypher itself
is exercised by running `make load` against a live instance, which validates the node
counts against the corpus and exits non-zero when they diverge.
"""

from __future__ import annotations

from gdpr_graphrag.load_neo4j import aggregate_references


def test_repeated_citations_collapse_into_one_edge_with_a_count():
    """Two articles citing each other twice must produce ONE edge, not two.

    Parallel edges would make every traversal count the same path repeatedly, quietly
    inflating any ranking built on top of the graph.
    """
    refs = [
        {"from": 6, "to": 9, "locator": "2", "context": "first mention of Article 9(2)"},
        {"from": 6, "to": 9, "locator": "", "context": "second mention of Article 9"},
        {"from": 6, "to": 17, "locator": "", "context": "a different target"},
    ]
    edges = {(e["from"], e["to"]): e for e in aggregate_references(refs)}

    assert len(edges) == 2
    assert edges[(6, 9)]["count"] == 2
    assert len(edges[(6, 9)]["contexts"]) == 2
    assert edges[(6, 9)]["locators"] == ["2"]      # empty locators dropped
    assert edges[(6, 17)]["count"] == 1


def test_context_is_kept_so_an_answer_can_cite_its_source():
    """The sentence behind an edge is the project's traceability claim — it must survive."""
    refs = [{"from": 28, "to": 46, "locator": "1", "context": "  referred to in Article 46(1)  "}]
    edge = aggregate_references(refs)[0]
    assert edge["contexts"] == ["referred to in Article 46(1)"]
