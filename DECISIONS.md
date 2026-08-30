# Decisions

Why this project is built the way it is. Each entry records what was chosen, what was
rejected, and the evidence behind it.

---

## 1. Deterministic parsing, not LLM extraction

**Chosen:** regular expressions over the semantic element ids in the EUR-Lex HTML
(`art_6`, `rct_47`, `cpt_V`). The language model is used once — to write the final answer.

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
the edge, and are named `SIMILAR_TO`. The API returns the score.

**Rejected:** an `ELABORATES` edge parsed from recital text, which was the original design.

**Why — measured, not assumed:** of the 173 recitals, only 15 mention "Article N" at all,
and most of those point outside the regulation — the Charter of Fundamental Rights, the
TFEU, Directive 95/46/EC. **Eight internal edges survive.** That is noise, not a relation.

The cause is not the parser. European recitals are written as deliberately loose prose; the
recital-to-article mapping that commercial tools display is *editorial*, produced by third
parties after publication, and absent from the official text.

Calling a similarity score an authoritative relationship would be the exact failure this
project argues against. `"related, score 0.82"` is defensible. `"elaborates"` would be a
claim the data does not support.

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

Verified on the corpus: 9 external captures discarded, each checked by hand; 0 survivors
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

## 7. Code is classified by how it fails, not by who typed it

**Chosen:** every block in this project is assigned a regime before it is written, decided
by one question — *can this be debugged at 2am, with the client waiting and no AI
available?* Code that fails **silently** is written by hand, or rewritten after being
generated. Code that fails **loudly** is generated and reviewed.

**Rejected:** "hand-written" as a quality claim in itself.

**Why:** authorship is a poor proxy for the property that actually matters. Hand-written
code nobody can explain is as unmaintainable as generated code nobody read; the failure
mode that hurts is not *where the code came from*, it is *not noticing when it is wrong*.

Applied here:

| Part | Regime | Reason |
|---|---|---|
| Hybrid retrieval, score threshold | written | The failure is silent — retrieval that ranks the wrong article looks identical to retrieval that works, until someone checks the citation |
| Graph model | designed here, Cypher generated | The node and edge model is the argument; the syntax is commodity |
| Parser | generated, reviewed | Asserted against known counts (99 / 173 / 11), so a regression fails the build rather than degrading answers |
| API layer, container stack | generated, reviewed | Breaks visibly and reproducibly |

This is also why the counts live in `settings.py` and are asserted in tests, and why every
discarded cross-reference is logged with its context in `parse_report.json`. Those are not
extra rigour — they are what moves the parser from the first category into the second.
