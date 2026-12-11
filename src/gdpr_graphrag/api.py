"""HTTP layer: POST /ask returns the answer, its citations and the path behind it."""

from __future__ import annotations

import json
import logging
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from neo4j import GraphDatabase
from neo4j.exceptions import DriverError, Neo4jError
from pydantic import BaseModel, Field

from gdpr_graphrag.answer import answer
from gdpr_graphrag.embed import as_query, embed_texts
from gdpr_graphrag.retrieve import retrieve
from gdpr_graphrag.settings import NEO4J_DATABASE, NEO4J_PASSWORD, NEO4J_URI, NEO4J_USER

log = logging.getLogger("uvicorn.error")


@asynccontextmanager
async def lifespan(app: FastAPI):
    with GraphDatabase.driver(NEO4J_URI, auth=(NEO4J_USER, NEO4J_PASSWORD)) as driver:
        app.state.driver = driver
        yield


app = FastAPI(title="GDPR GraphRAG", lifespan=lifespan)


class Question(BaseModel):
    question: str = Field(min_length=3, max_length=500)


class Article(BaseModel):
    number: int
    title: str
    score: float
    found_by: str


class Edge(BaseModel):
    source: int = Field(alias="from", serialization_alias="from")
    to: int
    quote: str


class Recital(BaseModel):
    number: int
    score: float
    articles: list[int]


class Answer(BaseModel):
    status: str
    answer: str | None
    citations: list[int]
    articles: list[Article]
    path: list[Edge]
    recitals: list[Recital]
    trace: dict[str, int]


@app.get("/health")
def health(request: Request) -> dict:
    try:
        request.app.state.driver.verify_connectivity()
    except (DriverError, Neo4jError) as e:
        raise HTTPException(503, "graph database unavailable") from e
    return {"status": "ok"}


@app.post("/ask")
def ask(body: Question, request: Request) -> Answer:
    marks = [time.perf_counter()]
    try:
        vector = embed_texts([as_query(body.question)])[0]
        marks.append(time.perf_counter())
        with request.app.state.driver.session(database=NEO4J_DATABASE) as session:
            context = retrieve(session, vector)
        marks.append(time.perf_counter())
        result = answer(body.question, context)
        marks.append(time.perf_counter())
    except Exception as e:      # every dependency here is remote; the cause goes to the log
        log.exception("ask failed")
        raise HTTPException(503, f"a dependency failed ({type(e).__name__})") from e

    stages = ("embed_ms", "retrieve_ms", "generate_ms")
    trace = {s: round((b - a) * 1000) for s, a, b in zip(stages, marks, marks[1:])}
    trace["tokens"] = result.pop("tokens")
    # One line per request. The question itself is not logged: users may type personal data.
    log.info(json.dumps({"event": "ask", "status": result["status"], **trace,
                         "articles": [a["number"] for a in context["articles"]],
                         "citations": result["citations"]}))
    return Answer(**result, articles=context["articles"], path=context["path"],
                  recitals=context["recitals"], trace=trace)
