"""Hybrid retrieval: vectors find where to start, citations decide where to go next.

    question -> nearest chunks -> seed articles -> one hop over REFERENCES -> ranked context

Two properties are deliberate, because getting them wrong would not raise anything:

* Neighbours are ranked against the question, not all included. The citation graph is
  dense around a few hubs: two outgoing hops from Article 28 reach 57 of the 99 articles,
  and Article 83 (fines) alone cites 43. Unranked traversal returns most of the regulation.
* Vector-only and hybrid return the SAME number of articles. Otherwise the hybrid would
  score better simply by being allowed to read more.
"""

from __future__ import annotations

CONTEXT_ARTICLES = 8      # total budget, for both modes
SEED_ARTICLES = 4         # of which the vector search picks this many in hybrid mode
CHUNK_POOL = 60           # chunks fetched; several usually belong to the same article
CONTEXT_RECITALS = 3

NEAREST_ARTICLES = """
MATCH (c:Chunk)
  SEARCH c IN (VECTOR INDEX chunk_embedding FOR $vector LIMIT $pool) SCORE AS score
MATCH (c)-[:CHUNK_OF]->(a:Article)
RETURN a.number AS number, max(score) AS score
ORDER BY score DESC, number LIMIT $limit
"""

# Both directions: "which article does this rule rely on" and "which article qualifies
# this rule" are equally useful, and the edge keeps the direction the text has.
CITATIONS = """
MATCH (s:Article)-[e:REFERENCES]-(n:Article)
WHERE s.number IN $seeds AND NOT n.number IN $seeds
CALL (n) {
  MATCH (c:Chunk)-[:CHUNK_OF]->(n)
  RETURN max(vector.similarity.cosine(c.embedding, $vector)) AS score }
RETURN n.number AS number, score, startNode(e).number AS source,
       endNode(e).number AS target, e.contexts[0] AS quote
"""

ARTICLES = """
MATCH (a:Article) WHERE a.number IN $numbers
RETURN a.number AS number, a.title AS title, a.text AS text
"""

RECITALS = """
MATCH (r:Recital)-[e:SIMILAR_TO]->(a:Article) WHERE a.number IN $numbers
WITH r, max(e.score) AS score, collect(a.number) AS articles,
     vector.similarity.cosine(r.embedding, $vector) AS relevance
RETURN r.number AS number, r.text AS text, score, articles
ORDER BY relevance DESC LIMIT $limit
"""


def choose_neighbours(citations: list[dict], limit: int) -> tuple[dict[int, float], list[dict]]:
    """Keep the `limit` cited articles closest to the question, with every edge that
    connects them to a seed. Ties break on article number so results are repeatable."""
    scores = {c["number"]: c["score"] for c in citations}
    kept = sorted(scores, key=lambda n: (-scores[n], n))[:limit]
    path = [{"from": c["source"], "to": c["target"], "quote": c["quote"]}
            for c in sorted(citations, key=lambda c: (c["source"], c["target"]))
            if c["number"] in kept]
    return {n: scores[n] for n in kept}, path


def retrieve(session, vector: list[float], budget: int = CONTEXT_ARTICLES,
             seed_limit: int = SEED_ARTICLES) -> dict:
    """Articles, the citation path between them, and related recitals.

    `vector` is the embedded question. With seed_limit == budget there is no room for
    neighbours: that is the plain vector-search baseline used by the evaluation.
    """
    seeds = {r["number"]: r["score"] for r in session.run(
        NEAREST_ARTICLES, vector=vector, pool=CHUNK_POOL, limit=seed_limit)}
    if not seeds:
        raise LookupError("the vector index is empty — run `make index`")

    neighbours, path = {}, []
    if seed_limit < budget:
        citations = session.run(CITATIONS, seeds=list(seeds), vector=vector).data()
        neighbours, path = choose_neighbours(citations, budget - len(seeds))

    scores = seeds | neighbours
    details = {r["number"]: r for r in session.run(ARTICLES, numbers=list(scores)).data()}
    return {
        "articles": [{**details[n], "score": scores[n],
                      "found_by": "vector" if n in seeds else "citation"} for n in scores],
        "path": path,
        "recitals": session.run(RECITALS, numbers=list(scores), vector=vector,
                                limit=CONTEXT_RECITALS).data(),
    }
