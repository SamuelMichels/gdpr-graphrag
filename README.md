# GDPR GraphRAG

**Question answering over the GDPR that returns the path it reasoned through — not just an answer.**

Vector search answers questions that live inside one article. Many legal questions do not.
Article 17(3)(d) limits the right to erasure for archiving and research, and sends the reader
to Article 89(1) for the safeguards that make the exception valid. An answer built from
Article 17 alone is incomplete, and nothing in it says so.

This service uses vector search to find where to start, follows the regulation's own
cross-references from there, and returns the answer together with the citations it followed,
each with the sentence that creates it.

> **Status:** complete and running locally in Docker, from parsing to API. There is no public
> deployment. Measured result: on the project's own questions the graph **does not improve
> retrieval** over plain vector search. What it adds is the path. See [Evaluation](#evaluation).

---

## Why the graph is real, not decoration

The GDPR is unusual: the cross-references are already in the text. Article 17 says
*"pursuant to Article 6(1)"*, and that sentence **is** an edge.

So the graph is extracted deterministically — regular expressions over structured HTML, no
LLM. That matters for three reasons:

- **Accuracy.** LLM entity extraction lands somewhere around 60–85% on domain text. Here the
  structure is exact and the counts are asserted in tests.
- **Cost.** No extraction passes. A language model writes the final answer and nothing else.
- **Auditability.** Every discarded candidate reference is written to a report with its
  surrounding context, so the extraction rules can be reviewed rather than trusted.

Extraction results, verified against the regulation:

| | |
|---|---|
| Articles | 99 |
| Recitals | 173 |
| Chapters | 11 |
| `REFERENCES` edges | 461 (318 unique pairs) |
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
        └── structural parser (deterministic)
                 ├── articles, chapters, REFERENCES ──→ graph
                 └── one chunk per paragraph ─────────→ embeddings, vector index
        │
        ▼
     Neo4j  —  graph and vector index in one database
        │
        ▼
   hybrid retrieval
   nearest chunks → 4 seed articles → 1 citation hop → 4 neighbours closest to the question
        │
        ▼
   answer from those 8 articles → citation check → FastAPI
```

One database, not two. Neo4j carries a native vector index, so there is no separate
vector store to deploy, sync or pay for.

### Graph model

**Nodes** — `Article`, `Chunk`, `Recital`, `Chapter`, `Section`

**Edges**

| Edge | Source | Meaning |
|---|---|---|
| `(Article)-[:REFERENCES]->(Article)` | text | an explicit cross-reference in the regulation |
| `(Article)-[:PART_OF]->(Chapter)` | structure | document hierarchy |
| `(Chunk)-[:CHUNK_OF]->(Article)` | structure | a paragraph, or one definition of Article 4 |
| `(Recital)-[:SIMILAR_TO {score}]->(Article)` | embeddings | statistical association, with its score exposed |

`SIMILAR_TO` is deliberately not called `ELABORATES`. Only 15 of the 173 recitals cite an
article number at all, and most of those point to other instruments — the recital-to-article
mapping everyone uses is editorial, added after publication, and absent from the official
text. Calling a similarity score an authoritative relationship would be the exact failure this
project argues against, so the edge carries its score and the API returns it.

---

### What `/ask` returns

| Field | |
|---|---|
| `status` | `answered`, `not_in_context` or `rejected_ungrounded` |
| `answer`, `citations` | the text, and the articles it relies on |
| `articles` | everything retrieved, with score and `found_by` (`vector` or `citation`) |
| `path` | each citation followed: `from`, `to` and the sentence in the regulation |
| `recitals` | related recitals with their similarity score |
| `trace` | milliseconds per stage, and tokens used |

An answer that cites an article it was not given is withheld, not returned with a warning.
This checks *which* articles are cited, not whether the article really supports the claim;
that still needs a reader, which is why the path comes back with it.

---

## Running it

You need Docker and a Gemini API key ([free tier](https://aistudio.google.com/apikey)).

```bash
cp .env.example .env          # then set GOOGLE_API_KEY
docker compose up --build     # starts Neo4j, loads and indexes the corpus, starts the API
```

Open <http://localhost:8000/docs>, or:

```bash
curl localhost:8000/ask -H "content-type: application/json" \
  -d '{"question": "What are the exceptions to the right to erasure?"}'
```

The first run embeds 414 chunks and 173 recitals, about 6 minutes on the free tier. If a rate limit interrupts it, run the
same command again: finished batches are kept.

For development (Python 3.11+):

```bash
make install && make test     # no network, database or key needed
make neo4j-up load index      # database, graph, embeddings
make serve                    # API with reload
make eval                     # vector-only vs hybrid, on evals/questions.json
```

Without `make`, each target in the [Makefile](Makefile) is a single command.
`make fetch data` rebuilds the parsed corpus from the official source.

The parsed corpus (`data/out/`) **is** committed — the regulation is a 2016 constant, so
`make install && make test` works offline, with no dependency on EUR-Lex being reachable.
The raw HTML is not. `make fetch` pulls it from the official source and refuses to save
anything that does not contain Article 99 and Recital 173, so a EUR-Lex error page can
never be parsed into a silently empty graph.

---

## Evaluation

[evals/questions.json](evals/questions.json) holds 18 questions with the articles a correct
answer needs: 4 that one article answers, 12 that need several, and 2 the GDPR does not
answer. They were labelled before any retrieval was run.

Both modes always return the same number of articles. The hybrid gives up half of its vector
results to make room for citations, so it can lose as well as win.

Results on the 12 questions that need several articles (recall of expected articles, and
questions where all of them were found):

| Articles returned | Vector only | Hybrid |
|---|---|---|
| 2 | 0.88 (9/12) | 0.79 (7/12) |
| 4 | 0.97 (11/12) | 0.94 (11/12) |
| 6 | 1.00 (12/12) | 0.94 (11/12) |
| **8** (used by the API) | **1.00 (12/12)** | **0.97 (11/12)** |

Both modes are perfect on the 4 single-article questions. The smaller sizes were added after
the first run, because at 8 articles vector search had already found everything.

**The graph does not earn its place as a way to find articles here.** The corpus is 99
articles that name their subjects plainly, and related articles use similar words, so vector
search finds both ends of a citation by itself. The question the hybrid misses is the
processor transferring data abroad: Article 44 is cited by only one article, and giving up
vector results pushed it out.

What vector search does not return is *why* two articles belong together. The graph supplies
that: the citation, its direction and the sentence that creates it.

**Generated answers:** 18 of 18 had the expected status, including both questions the GDPR
does not answer. That is not the same as 18 correct answers. Reading them found one that cites
the right articles and misstates the rule: on direct marketing it makes erasure depend on there
being "no overriding legitimate grounds", a condition Article 17(1)(c) attaches only to the
other kind of objection. The citation check cannot catch this.

Every retrieved list and answer is in [data/out/eval.json](data/out/eval.json); reproduce it
with `python -m gdpr_graphrag.evaluate --answers`.

The set is small and written by the same person who built the system. It can expose a bad
design; it cannot prove a general improvement.

---

## Known limits

- **One hop.** A question whose articles are linked only through a third one depends on
  vector search to find both. Article 28 (processors) never cites Chapter V (transfers), so
  "processor transferring data outside the EU" is such a case.
- **No `Term` nodes.** Which articles depend on a definition is not modelled.
- **No authentication or rate limiting.** Each `/ask` spends model quota, so both are needed
  before a public deployment.

Design choices and rejected alternatives are in [DECISIONS.md](DECISIONS.md).

---

## Source

Regulation (EU) 2016/679 — [EUR-Lex, CELEX 32016R0679](https://eur-lex.europa.eu/legal-content/EN/TXT/HTML/?uri=CELEX:32016R0679)
(OJ L 119, 4.5.2016). The `TXT/XML` endpoint for this CELEX returns a metadata notice with
none of the legal text; `TXT/HTML` is the usable source and carries semantic element ids.
