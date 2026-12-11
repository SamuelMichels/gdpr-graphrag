"""Does the graph help? Compare vector-only and hybrid retrieval on labelled questions.

Expected articles were labelled by reading the regulation, before any retrieval was run.
Both modes return the same number of articles, so neither wins by reading more.

    python -m gdpr_graphrag.evaluate             retrieval only
    python -m gdpr_graphrag.evaluate --answers   also generate and check the answers
"""

from __future__ import annotations

import json
import sys

from google.genai.errors import APIError
from neo4j import GraphDatabase

from gdpr_graphrag.answer import ANSWER_MODEL, answer
from gdpr_graphrag.embed import EMBEDDING_MODEL, as_query, embed_texts
from gdpr_graphrag.retrieve import CONTEXT_ARTICLES, retrieve
from gdpr_graphrag.settings import (
    EVAL_QUESTIONS,
    EVAL_REPORT,
    NEO4J_DATABASE,
    NEO4J_PASSWORD,
    NEO4J_URI,
    NEO4J_USER,
)

# Smaller budgets than the one in use show whether a tie only means "both found everything".
BUDGETS = (2, 4, 6, CONTEXT_ARTICLES)


def recall(expected: list[int], found: list[int]) -> float:
    return len(set(expected) & set(found)) / len(expected)


def summarise(rows: list[dict], mode: str, budget: int) -> dict:
    """Mean recall, and how many questions got every article they need."""
    scores = [recall(r["expected"], r[mode][str(budget)]) for r in rows]
    return {"recall": round(sum(scores) / len(scores), 3),
            "complete": sum(s == 1 for s in scores), "questions": len(scores)}


def main() -> None:
    questions = json.loads(EVAL_QUESTIONS.read_text(encoding="utf-8"))
    vectors = embed_texts([as_query(q["question"]) for q in questions], attempts=8)
    with (GraphDatabase.driver(NEO4J_URI, auth=(NEO4J_USER, NEO4J_PASSWORD)) as driver,
          driver.session(database=NEO4J_DATABASE) as session):
        for q, vector in zip(questions, vectors):
            for mode, share in (("vector", 1), ("hybrid", 2)):
                q[mode] = {str(b): [a["number"] for a in
                                    retrieve(session, vector, b, b // share)["articles"]]
                           for b in BUDGETS}
            if "--answers" in sys.argv:
                try:
                    result = answer(q["question"], retrieve(session, vector), attempts=8)
                except APIError as e:      # an overloaded model must not void the whole run
                    result = {"status": f"error_{e.code}", "answer": None, "citations": []}
                q |= {k: result[k] for k in ("status", "answer", "citations")}

    summary = {kind: {mode: {str(b): summarise([q for q in questions if q["kind"] == kind],
                                               mode, b) for b in BUDGETS}
                      for mode in ("vector", "hybrid")} for kind in ("single", "multi")}
    for kind, modes in summary.items():
        for mode, budgets in modes.items():
            for b, s in budgets.items():
                print(f"{kind:7} {mode:7} {b} articles   recall {s['recall']:.2f}   "
                      f"complete {s['complete']}/{s['questions']}")
    for q in questions:
        lost = {m: sorted(set(q["expected"]) - set(q[m][str(CONTEXT_ARTICLES)]))
                for m in ("vector", "hybrid")}
        if lost["vector"] != lost["hybrid"]:
            print(f"  differs: missing vector={lost['vector']} hybrid={lost['hybrid']}"
                  f"  {q['question']}")
    if "--answers" in sys.argv:
        wanted = {True: "answered", False: "not_in_context"}
        ok = sum(q["status"] == wanted[bool(q["expected"])] for q in questions)
        summary["answers_with_expected_status"] = f"{ok}/{len(questions)}"
        print("answers with the expected status", summary["answers_with_expected_status"])

    EVAL_REPORT.write_text(json.dumps(
        {"embedding_model": EMBEDDING_MODEL, "answer_model": ANSWER_MODEL,
         "summary": summary, "questions": questions}, indent=2), encoding="utf-8")
    print(f"details in {EVAL_REPORT}")


if __name__ == "__main__":
    main()
