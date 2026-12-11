"""Load the parsed GDPR corpus into Neo4j.

Reads data/out/gdpr.json — never the raw HTML — so a fresh clone can build the graph
with no network. The load is idempotent: nodes are MERGEd on their natural identifier, and
the corpus edges are dropped and rebuilt, so an edge the parser no longer produces does not
survive a reload. Nodes are kept because embeddings live on them.

What is deliberately NOT loaded: relations.elaborates. It is evidence for
decision 2 in DECISIONS.md, not a relation the text supports. Recital-to-article
links arrive in the next block as SIMILAR_TO, carrying their similarity score.
"""

from __future__ import annotations

import json
import sys
from collections import defaultdict

from neo4j import GraphDatabase

from gdpr_graphrag.settings import (
    CORPUS_JSON,
    EXPECTED_ARTICLES,
    EXPECTED_CHAPTERS,
    EXPECTED_RECITALS,
    NEO4J_DATABASE,
    NEO4J_PASSWORD,
    NEO4J_URI,
    NEO4J_USER,
)

CONSTRAINTS = [
    "CREATE CONSTRAINT article_number IF NOT EXISTS FOR (a:Article) REQUIRE a.number IS UNIQUE",
    "CREATE CONSTRAINT recital_number IF NOT EXISTS FOR (r:Recital) REQUIRE r.number IS UNIQUE",
    "CREATE CONSTRAINT chapter_number IF NOT EXISTS FOR (c:Chapter) REQUIRE c.number IS UNIQUE",
    "CREATE CONSTRAINT section_id     IF NOT EXISTS FOR (s:Section) REQUIRE s.id     IS UNIQUE",
]


def aggregate_references(references: list[dict]) -> list[dict]:
    """Collapse reference occurrences into one edge per (from, to) pair.

    One edge per occurrence would make a multigraph: the same path counted three times
    during traversal, inflating any downstream ranking. The occurrence count and the
    surrounding sentences are kept as edge properties instead — the sentence is what
    lets an answer cite *why* two articles are linked.
    """
    pairs: dict[tuple[int, int], dict] = defaultdict(lambda: {"locators": [], "contexts": []})
    for ref in references:
        bucket = pairs[(ref["from"], ref["to"])]
        if ref["locator"]:
            bucket["locators"].append(ref["locator"])
        bucket["contexts"].append(ref["context"].strip())
    return [
        {"from": src, "to": dst, "count": len(v["contexts"]),
         "locators": sorted(set(v["locators"])), "contexts": v["contexts"]}
        for (src, dst), v in pairs.items()
    ]


def load(doc: dict, session) -> None:
    for stmt in CONSTRAINTS:
        session.run(stmt)

    # MERGE alone never removes an edge that left the corpus
    session.run("MATCH ()-[e:REFERENCES|REFERENCES_CHAPTER|PART_OF|IN_SECTION]->() DELETE e")

    session.run(
        "UNWIND $rows AS row MERGE (c:Chapter {number: row.number}) "
        "SET c.roman = row.roman, c.title = row.title",
        rows=doc["chapters"])

    session.run(
        "UNWIND $rows AS row MERGE (s:Section {id: row.id}) "
        "SET s.number = row.number, s.title = row.title "
        "WITH s, row MATCH (c:Chapter {number: row.chapter}) MERGE (s)-[:PART_OF]->(c)",
        rows=doc["sections"])

    session.run(
        "UNWIND $rows AS row MERGE (a:Article {number: row.number}) "
        "SET a.title = row.title, a.text = row.text, a.chapter = row.chapter",
        rows=[{k: a[k] for k in ("number", "title", "text", "chapter")} for a in doc["articles"]])

    session.run(
        "UNWIND $rows AS row MERGE (r:Recital {number: row.number}) SET r.text = row.text",
        rows=doc["recitals"])

    # structural: an article belongs to a chapter, and optionally to a section
    session.run(
        "UNWIND $rows AS row MATCH (a:Article {number: row.number}), (c:Chapter {number: row.chapter}) "
        "MERGE (a)-[:PART_OF]->(c)",
        rows=[a for a in doc["articles"] if a["chapter"] is not None])
    session.run(
        "UNWIND $rows AS row MATCH (a:Article {number: row.number}), (s:Section {id: row.section}) "
        "MERGE (a)-[:IN_SECTION]->(s)",
        rows=[a for a in doc["articles"] if a.get("section")])

    # the point of the project: article-to-article citations
    session.run(
        "UNWIND $rows AS row MATCH (a:Article {number: row.from}), (b:Article {number: row.to}) "
        "MERGE (a)-[e:REFERENCES]->(b) "
        "SET e.count = row.count, e.locators = row.locators, e.contexts = row.contexts",
        rows=aggregate_references(doc["relations"]["references"]))

    # textual citation of a whole chapter — NOT the structural PART_OF above
    session.run(
        "UNWIND $rows AS row MATCH (a:Article {number: row.from_article}), (c:Chapter {number: row.to_chapter}) "
        "MERGE (a)-[:REFERENCES_CHAPTER]->(c)",
        rows=doc["relations"]["article_to_chapter"])


def counts(session) -> dict:
    q = ("MATCH (a:Article) WITH count(a) AS articles "
         "MATCH (r:Recital) WITH articles, count(r) AS recitals "
         "MATCH (c:Chapter) WITH articles, recitals, count(c) AS chapters "
         "MATCH (s:Section) WITH articles, recitals, chapters, count(s) AS sections "
         "MATCH ()-[e:REFERENCES]->() WITH articles, recitals, chapters, sections, count(e) AS refs "
         "MATCH ()-[p:PART_OF]->() WITH articles, recitals, chapters, sections, refs, count(p) AS part_of "
         "MATCH ()-[x:REFERENCES_CHAPTER]->() "
         "RETURN articles, recitals, chapters, sections, refs, part_of, count(x) AS ref_chapter")
    return session.run(q).single().data()


def main() -> None:
    doc = json.loads(CORPUS_JSON.read_text(encoding="utf-8"))
    with GraphDatabase.driver(NEO4J_URI, auth=(NEO4J_USER, NEO4J_PASSWORD)) as driver:
        driver.verify_connectivity()
        with driver.session(database=NEO4J_DATABASE) as session:
            load(doc, session)
            got = counts(session)

    for key, expected in (("articles", EXPECTED_ARTICLES), ("recitals", EXPECTED_RECITALS),
                          ("chapters", EXPECTED_CHAPTERS),
                          ("refs", len(aggregate_references(doc["relations"]["references"])))):
        if got[key] != expected:
            print(f"FAIL {key}: graph has {got[key]}, corpus expects {expected}", file=sys.stderr)
            raise SystemExit(1)

    print(f"loaded into {NEO4J_URI}/{NEO4J_DATABASE}")
    for k, v in got.items():
        print(f"  {k:14} {v}")


if __name__ == "__main__":
    main()
