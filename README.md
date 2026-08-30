# GDPR GraphRAG

**Question answering over the GDPR that returns the path it reasoned through — not just an answer.**

Vector search alone answers questions that live inside one article. It fails on the questions
lawyers actually ask, because those span several articles connected by cross-reference:
*"What obligations apply to a processor transferring personal data outside the EU?"* needs
Article 28, then Chapter V, then Articles 44–49.

This service seeds a graph traversal with vector search, walks the regulation's real
cross-reference structure, and returns the traversal path alongside the answer. Every claim
is anchored to an article you can open and read.

> **Status:** in development. The corpus parser is complete and tested; graph loading,
> retrieval and the API are being built. This section will be replaced by a demo GIF and a
> live URL when the service is deployed.

---

## Why the graph is real, not decoration

The GDPR is unusual: the cross-references are already in the text. Article 17 says
*"pursuant to Article 6(1)"*, and that sentence **is** an edge.

So the graph is extracted deterministically — regular expressions over structured HTML, no
LLM. That matters for three reasons:

- **Accuracy.** LLM entity extraction lands somewhere around 60–85% on domain text. Here the
  structure is exact and the counts are asserted in tests.
- **Cost.** No extraction passes. The language model is used once, to write the final answer.
- **Auditability.** Every discarded candidate reference is written to a report with its
  surrounding context, so the extraction rules can be reviewed rather than trusted.

Extraction results, verified against the regulation:

| | |
|---|---|
| Articles | 99 |
| Recitals | 173 |
| Chapters | 11 |
| `REFERENCES` edges | 465 (322 unique pairs) |
| References resolving to a non-existent article | 0 |

The failure mode worth naming: the GDPR also cites Directive 95/46/EC, Regulation (EU)
No 182/2011 and the Treaty. A naive `Article \d+` pattern turns those into edges pointing
nowhere, and the graph looks fine while being wrong. Those citations are detected and
discarded — and the discards are logged so the rule can be checked.

---

## Architecture

```
EUR-Lex HTML (official source)
        │
        ├── structural parser (deterministic) ──→ nodes + edges
        └── chunking + embeddings ─────────────→ vector index
        │
        ▼
     Neo4j  —  graph and vector index in one database
        │
        ▼
   hybrid retrieval
   vector search → seed nodes → 1–2 hop traversal → expanded context
        │
        ▼
   FastAPI  →  Docker  →  public deployment
```

One database, not two. Neo4j carries a native vector index, so there is no separate
vector store to deploy, sync or pay for.

### Graph model

**Nodes** — `Article`, `Recital`, `Chapter`, `Section`

**Edges**

| Edge | Source | Meaning |
|---|---|---|
| `(Article)-[:REFERENCES]->(Article)` | text | an explicit cross-reference in the regulation |
| `(Article)-[:PART_OF]->(Chapter)` | structure | document hierarchy |
| `(Recital)-[:SIMILAR_TO {score}]->(Article)` | embeddings | statistical association, with its score exposed |

`SIMILAR_TO` is deliberately not called `ELABORATES`. Only 15 of the 173 recitals cite an
article number at all, and most of those point to other instruments — the recital-to-article
mapping everyone uses is editorial, added after publication, and absent from the official
text. Calling a similarity score an authoritative relationship would be the exact failure this
project argues against, so the edge carries its score and the API returns it.

---

## Running it

```bash
cp .env.example .env          # set NEO4J_LOCAL_PASSWORD
make install
make fetch                    # download the official text from EUR-Lex
make data                     # parse into data/out/gdpr.json
make test
make neo4j-up                 # local Neo4j at http://localhost:7474
```

The parsed corpus (`data/out/`) **is** committed — the regulation is a 2016 constant, so
`make install && make test` works offline, with no dependency on EUR-Lex being reachable.
The raw HTML is not. `make fetch` pulls it from the official source and refuses to save
anything that does not contain Article 99 and Recital 173, so a EUR-Lex error page can
never be parsed into a silently empty graph.

---

## Source

Regulation (EU) 2016/679 — [EUR-Lex, CELEX 32016R0679](https://eur-lex.europa.eu/legal-content/EN/TXT/HTML/?uri=CELEX:32016R0679)
(OJ L 119, 4.5.2016). The `TXT/XML` endpoint for this CELEX returns a metadata notice with
none of the legal text; `TXT/HTML` is the usable source and carries semantic element ids.
