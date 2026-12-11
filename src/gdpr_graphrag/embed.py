"""Embeddings, the vector index and the SIMILAR_TO edges.

Run after load_neo4j. Splits every article into Chunk nodes, embeds chunks and recitals,
and links each recital to the articles it most resembles.

Re-running is cheap: each node stores a fingerprint of the exact text and model behind its
vector, and only nodes whose fingerprint changed are embedded again. That also makes the
build resumable when the free tier interrupts it.
"""

from __future__ import annotations

import hashlib
import json
import re

from neo4j import GraphDatabase

from gdpr_graphrag.settings import (
    CORPUS_JSON,
    GOOGLE_API_KEY,
    NEO4J_DATABASE,
    NEO4J_PASSWORD,
    NEO4J_URI,
    NEO4J_USER,
)

# Chosen over gemini-embedding-001 for the 8,192-token window (vs 2,048) and because -001
# has a shutdown date (2028-05-14). Hosted rather than local so the API image carries no
# model weights; the price is that running the project needs GOOGLE_API_KEY.
EMBEDDING_MODEL = "gemini-embedding-2"

# Google recommends 768, 1536 or 3072. Changing it means dropping the vector index.
EMBEDDING_DIM = 768

# ponytail: fixed batch size, tune only if the API rejects it.
BATCH_SIZE = 50

# A rank cut, not a score threshold: absolute cosine values are specific to a model, so a
# cut such as "0.8" would silently change meaning with EMBEDDING_MODEL. The score stays on
# the edge for the reader to judge.
MAX_ARTICLES_PER_RECITAL = 3


# --------------------------------------------------------------------------
# text -> vector
# --------------------------------------------------------------------------

def as_document(title: str, text: str) -> str:
    """Corpus side of an asymmetric retrieval pair. This model has no `task_type`: the
    task goes into the text, in the formats given by Google's docs."""
    return f"title: {title} | text: {text}"


def as_query(text: str) -> str:
    """Question side. Embedding a question with the document format also works — just
    worse, and without raising — which is why the two formats are named functions."""
    return f"task: search result | query: {text}"


def gemini(attempts: int):
    """A Gemini client that retries rate limits and transient errors.

    Indexing can afford to wait out a per-minute quota; a live request cannot.
    """
    # Imported here so the parser and the loader work without the API client.
    from google import genai
    from google.genai import types

    if not GOOGLE_API_KEY:
        raise RuntimeError("GOOGLE_API_KEY is empty — set it in .env (see .env.example)")
    return genai.Client(
        api_key=GOOGLE_API_KEY,
        http_options=types.HttpOptions(
            timeout=60_000,
            retry_options=types.HttpRetryOptions(
                attempts=attempts, initial_delay=2, max_delay=60)))


def embed_texts(texts: list[str], attempts: int = 2) -> list[list[float]]:
    """One vector per text, same order. Pass texts through as_document()/as_query() first.

    Each text is wrapped in its own Content: given a bare list of strings this model
    returns ONE aggregated vector for the whole list, without raising.
    """
    from google.genai import types

    client = gemini(attempts)
    out: list[list[float]] = []
    for start in range(0, len(texts), BATCH_SIZE):
        batch = texts[start: start + BATCH_SIZE]
        response = client.models.embed_content(
            model=EMBEDDING_MODEL,
            contents=[types.Content(parts=[types.Part(text=t)]) for t in batch],
            config=types.EmbedContentConfig(output_dimensionality=EMBEDDING_DIM),
        )
        if len(response.embeddings) != len(batch):
            raise RuntimeError(
                f"sent {len(batch)} texts, got {len(response.embeddings)} embeddings")
        out.extend(e.values for e in response.embeddings)
    return out


# --------------------------------------------------------------------------
# chunking
# --------------------------------------------------------------------------

DEFINITION = re.compile(r"\((\d{1,2})\) (?=')")


def chunks_for(article: dict) -> list[dict]:
    """Split an article into the units a question is actually about.

    One vector for all of Article 28 is the average of ten different obligations, and a
    question about any one of them matches it weakly. Paragraphs are the regulation's own
    unit. Article 4 has none — it is a list of definitions — so it splits by definition.
    The remaining articles without paragraphs are short and stay whole.
    """
    number, text = article["number"], article["text"]
    if number == 4:
        marks = list(DEFINITION.finditer(text))
        ends = [m.start() for m in marks[1:]] + [len(text)]
        parts = [(m[1], text[m.start():end].strip()) for m, end in zip(marks, ends)]
    elif article["paragraphs"]:
        parts = [(p["number"], p["text"]) for p in article["paragraphs"]]
    else:
        parts = [(0, text)]
    return [{"id": f"{number}.{part}", "article": number, "text": body,
             "document": as_document(f"Article {number} {article['title']}", body)}
            for part, body in parts]


# --------------------------------------------------------------------------
# graph writes
# --------------------------------------------------------------------------

def fingerprint(document: str) -> str:
    return hashlib.sha256(f"{EMBEDDING_MODEL}:{EMBEDDING_DIM}:{document}".encode()).hexdigest()


def write_chunks(session, chunks: list[dict]) -> None:
    session.run("CREATE CONSTRAINT chunk_id IF NOT EXISTS FOR (c:Chunk) REQUIRE c.id IS UNIQUE")
    session.run("MATCH (c:Chunk) WHERE NOT c.id IN $ids DETACH DELETE c",
                ids=[c["id"] for c in chunks])
    session.run(
        "UNWIND $rows AS row MATCH (a:Article {number: row.article}) "
        "MERGE (c:Chunk {id: row.id}) SET c.text = row.text MERGE (c)-[:CHUNK_OF]->(a)",
        rows=[{k: c[k] for k in ("id", "article", "text")} for c in chunks])
    session.run(
        "CREATE VECTOR INDEX chunk_embedding IF NOT EXISTS FOR (c:Chunk) ON (c.embedding) "
        "OPTIONS {indexConfig: {`vector.dimensions`: $dim, "
        "`vector.similarity_function`: 'cosine'}}", dim=EMBEDDING_DIM)


def embed_missing(session, label: str, key: str, documents: dict) -> int:
    """Embed the nodes whose fingerprint is absent or stale. Returns how many."""
    current = {r["id"]: r["fp"] for r in session.run(
        f"MATCH (n:{label}) RETURN n.{key} AS id, n.fingerprint AS fp")}
    todo = [(i, doc) for i, doc in documents.items() if current[i] != fingerprint(doc)]
    for start in range(0, len(todo), BATCH_SIZE):      # saved per batch, so it can resume
        batch = todo[start: start + BATCH_SIZE]
        vectors = embed_texts([doc for _, doc in batch], attempts=8)
        session.run(
            f"UNWIND $rows AS row MATCH (n:{label} {{{key}: row.id}}) "
            "SET n.embedding = row.embedding, n.fingerprint = row.fp",
            rows=[{"id": i, "embedding": v, "fp": fingerprint(doc)}
                  for (i, doc), v in zip(batch, vectors)]).consume()
    return len(todo)


def link_recitals(session) -> dict:
    """Recital -> its closest articles. An article scores as its best-matching chunk."""
    session.run("MATCH ()-[e:SIMILAR_TO]->() DELETE e")
    return session.run(
        "MATCH (r:Recital) "
        "CALL (r) { "
        "  MATCH (c:Chunk)-[:CHUNK_OF]->(a:Article) "
        "  WITH a, max(vector.similarity.cosine(r.embedding, c.embedding)) AS score "
        "  ORDER BY score DESC LIMIT $top RETURN a, score } "
        "MERGE (r)-[e:SIMILAR_TO]->(a) SET e.score = score "
        "RETURN count(e) AS edges, min(score) AS min, "
        "percentileCont(score, 0.5) AS median, max(score) AS max",
        top=MAX_ARTICLES_PER_RECITAL).single().data()


def main() -> None:
    doc = json.loads(CORPUS_JSON.read_text(encoding="utf-8"))
    chunks = [c for a in doc["articles"] for c in chunks_for(a)]
    recitals = {r["number"]: as_document(f"Recital {r['number']}", r["text"])
                for r in doc["recitals"]}
    with (GraphDatabase.driver(NEO4J_URI, auth=(NEO4J_USER, NEO4J_PASSWORD)) as driver,
          driver.session(database=NEO4J_DATABASE) as session):
        write_chunks(session, chunks)
        n = embed_missing(session, "Chunk", "id", {c["id"]: c["document"] for c in chunks})
        print(f"chunks    {len(chunks)} ({n} embedded now)")
        n = embed_missing(session, "Recital", "number", recitals)
        print(f"recitals  {len(recitals)} ({n} embedded now)")
        session.run("CALL db.awaitIndexes(300)")
        s = link_recitals(session)
    print(f"SIMILAR_TO {s['edges']} edges, score min {s['min']:.3f} "
          f"median {s['median']:.3f} max {s['max']:.3f}")


if __name__ == "__main__":
    main()
