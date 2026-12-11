# Decisions

Why this project is built the way it is. Each entry records what was chosen, what was
rejected, and the evidence behind it.

---

## 1. Deterministic parsing, not LLM extraction

**Chosen:** regular expressions over the semantic element ids in the EUR-Lex HTML
(`art_6`, `rct_47`, `cpt_V`). A language model only writes the final answer.

**Rejected:** LLM-based entity and relation extraction, the common approach in GraphRAG
tutorials.

**Why:** LLM entity extraction lands somewhere around 60–85% accuracy on domain text. On a
corpus whose entire value proposition is traceability, a graph that is 80% right is worse
than no graph — it is confidently wrong, and the error is invisible at query time. Rules
are exact here because the structure is already in the document: the GDPR literally says
*"pursuant to Article 6(1)"*, and that sentence **is** an edge.

The counts are asserted in tests, so a regression in the rules fails the build rather than
degrading the answers.

---

## 2. `SIMILAR_TO`, not `ELABORATES`

**Chosen:** recital-to-article edges come from embedding similarity, carry their score on
the edge, and are named `SIMILAR_TO`. The API returns the score. Each recital links to its
three closest articles, and an article scores as its best-matching chunk.

**Rejected:** an `ELABORATES` edge parsed from recital text, which was the original design.

**Why — measured, not assumed:** of the 173 recitals, only 15 mention "Article N" at all,
and **every one of them points outside the regulation** — the Charter of Fundamental Rights,
the TFEU, Directive 95/46/EC, an Annex to a Commission Recommendation. **Zero internal
edges exist.** Not "too few to be useful": none.

An earlier version of this file read "eight internal edges survive". Those eight were the
external-reference filter leaking — it required a preposition immediately before the
instrument, so `Article 16(2) TFEU` and `Articles 12 to 15 of that Directive` escaped it.
The same leak had put four wrong `REFERENCES` edges in the article graph
(`Art.2 -> 12/13/14/15`, all pointing at Directive 2000/31/EC), which is why the count in
the README is 318 unique pairs and not 322. One leak remains, logged in `parse_gdpr.py`:
a coordinated list where only the last member is qualified. It is external too.

The cause is not the parser. European recitals are written as deliberately loose prose; the
recital-to-article mapping that commercial tools display is *editorial*, produced by third
parties after publication, and absent from the official text.

Calling a similarity score an authoritative relationship would be the exact failure this
project argues against. `"related, score 0.82"` is defensible. `"elaborates"` would be a
claim the data does not support.

**Why a rank cut and not a score threshold:** absolute cosine values are specific to a
model. A cut such as "above 0.8" would change meaning without any error when the model
changes. The cost is that a recital with no good match still gets three links, which is why
the score stays visible.

---

## 3. One database, not two

**Chosen:** Neo4j, using its native vector index alongside the graph. The local stack runs
the current CalVer line (`2026.07-community`), the same line Aura tracks, so development
and deployment speak the same Cypher dialect.

**Rejected:** Neo4j for the graph plus Chroma, FAISS or Pinecone for vectors.

**Why:** the native index removes an entire component — nothing to deploy separately, keep
in sync, or pay for. Two stores means two sources of truth for the same corpus and a class
of bug where the vector index and the graph disagree about what exists. Fewer moving parts
is also a selling point in itself for a system meant to be handed over.

---

## 4. Cross-references are filtered, and the discards are logged

**Chosen:** candidate references matching `Article \d+` are checked against their
surrounding context and discarded when they cite another legal instrument. Every discard is
written to `data/out/parse_report.json` with the text around it.

**Why:** the GDPR cites Directive 95/46/EC, Regulation (EU) No 182/2011 and the Treaty. A
naive pattern turns those into edges pointing at GDPR articles that have nothing to do with
the citation. The graph then looks healthy — right node count, plausible edge count — while
being wrong.

Verified on the corpus: 10 external captures discarded in the articles, each logged with its context; 0 survivors
carrying "of Directive/Decision/Treaty" context; 0 references resolving to a non-existent
article.

The report exists so the rules can be **reviewed** rather than trusted. A reader who
disagrees with a discard can see exactly what was thrown away and why.

---

## 5. The parsed corpus is committed; the raw HTML is not

**Chosen:** `data/out/gdpr.json` and `data/out/parse_report.json` are in the repository.
`data/raw/gdpr.html` is not.

**Why:** Regulation (EU) 2016/679 was published in 2016 and does not change. This is a
constant, not evolving data, so the usual argument against committing derived artefacts
does not apply. Committing it means the test suite and a local run work with no network and
no dependency on EUR-Lex staying reachable — and the audit report is the evidence behind
every claim in the README.

The raw HTML stays out because `make fetch` reproduces it, with validation that refuses to
save an error page.

---

## 6. Isolated articles are correct, not a parsing failure

Seventeen articles have no outgoing references: 1, 50, 52, 53, 72, 73, 75, 81, 85–88, 91,
94–96, 99.

Their text does not contain the word "Article". They are scope provisions, EDPB
institutional rules and final clauses. Isolated is the right answer for them, and a parser
that produced edges here would be inventing them.

---

## 7. Code that fails silently needs a check that makes it loud

**Chosen:** before a block is written, one question is asked: *if this were wrong, would
anything tell me?* Where the answer is no, the design is recorded here and the block gets a
check that fails.

**Rejected:** trusting a block because of who, or what, wrote it. This project is built with
AI assistance. Generated code nobody read and hand-written code nobody can explain fail the
same way.

| Part | How it fails without a check | What makes it loud |
|---|---|---|
| Parser | a missing article looks like a smaller graph | counts asserted (99 / 173 / 11), discards logged |
| Embedding call | a list of strings returns one merged vector, no error | one `Content` per text, count compared |
| Chunking | dropped text is simply never found | a test that chunks rebuild every article word for word |
| Graph load | edges removed from the corpus survive a reload | edges rebuilt on each load, counts compared |
| Retrieval | the wrong article looks like the right one | labelled questions, against a baseline of equal size |
| Answer | a made-up citation reads like a real one | citations checked against what was retrieved |

The API and the containers break visibly, so they only get ordinary tests.

---

## 8. One vector per paragraph, not per article

**Chosen:** 414 chunks: each numbered paragraph, each of the 26 definitions in Article 4, and
the whole text of the short articles that have no paragraphs. Retrieval still returns whole
articles; chunks only decide which ones.

**Rejected:** one vector per article, and fixed-size windows.

**Why:** Article 28 holds ten obligations. One vector for all of them is their average, and a
question about any single one matches it weakly. Fixed-size windows would cut across the
units the regulation itself defines and cites.

---

## 9. One citation hop, ranked against the question

**Chosen:** four seed articles from vector search, then their direct citations in both
directions, keeping the four closest to the question.

**Rejected:** following two or more hops, and including every neighbour.

**Why — measured on this graph:** two outgoing hops from Article 28 reach 57 of the 99
articles. The cause is hubs: Article 83 (fines) alone cites 43. A traversal that returns half
the regulation is not retrieval, and the hubs would appear in every answer. Ranking by
similarity lets Article 83 in when the question is about fines and keeps it out otherwise.

The cost: articles two citations apart are only found if vector search finds both.

---

## 10. Hosted embeddings, `gemini-embedding-2`

**Chosen:** Gemini Embedding 2 at 768 dimensions.

**Rejected:** a local model, and `gemini-embedding-001`.

**Why:** the question has to be embedded on every request, so a local model would put its
weights in the API image. `-001` has a shutdown date (May 2028) and a 2,048-token window
against 8,192. The price is an API key and a network dependency. If the model is retired, the
corpus has to be embedded again; each vector is stored with a fingerprint of its model and
text, so that happens on the next `make index` instead of mixing two models in one index.

---

## 11. The baseline gets the same budget as the hybrid

**Chosen:** vector-only and hybrid both return eight articles, and the evaluation reports the
questions where they differ.

**Rejected:** comparing the seeds alone with seeds plus neighbours.

**Why:** that version cannot lose. Adding articles never lowers recall, so it would show an
improvement even if the neighbours were chosen at random.

**Result:** the hybrid does not win at any budget (see the README). The four-plus-four split
was fixed before the first run and has not been tuned since: adjusting it on the same 12
questions until it wins would measure the adjusting. The graph stays for the path it returns,
not for recall.

---

## 12. A small model writes the answer

**Chosen:** `gemini-3.5-flash-lite`.

**Rejected:** the larger Flash models (3.5 to 3.8).

**Why:** tried on the free tier on 2026-12-11, most calls to them failed with 503 or 504 and
the rest took 13 to 25 seconds, against about 2 for this one. That is a handful of calls on one
day, enough to choose a default and not a benchmark. The task is writing from supplied text,
and the evaluation shows its limit: one answer cited correctly and still misread the rule.
