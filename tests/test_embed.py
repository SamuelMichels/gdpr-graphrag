"""Embedding and chunking, for the mistakes that would not raise by themselves."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from gdpr_graphrag import embed
from gdpr_graphrag.settings import CORPUS_JSON

ARTICLES = {a["number"]: a for a in
            json.loads(CORPUS_JSON.read_text(encoding="utf-8"))["articles"]}


def fake_gemini(monkeypatch, vectors_for):
    def embed_content(model, contents, config):
        return SimpleNamespace(
            embeddings=[SimpleNamespace(values=v) for v in vectors_for(contents)])
    client = SimpleNamespace(models=SimpleNamespace(embed_content=embed_content))
    monkeypatch.setattr(embed, "gemini", lambda attempts: client)


def test_each_text_is_sent_as_its_own_content(monkeypatch):
    """A bare list of strings comes back as one aggregated vector on this model."""
    seen = []
    fake_gemini(monkeypatch, lambda contents: seen.extend(contents) or [[1.0]] * len(contents))
    assert len(embed.embed_texts(["a", "b"])) == 2
    assert [c.parts[0].text for c in seen] == ["a", "b"]


def test_an_aggregated_response_is_refused(monkeypatch):
    fake_gemini(monkeypatch, lambda contents: [[1.0]])
    with pytest.raises(RuntimeError, match="sent 2 texts, got 1"):
        embed.embed_texts(["a", "b"])


def test_question_and_document_formats_differ():
    assert embed.as_query("x") != embed.as_document("", "x")


def test_article_4_yields_all_26_definitions():
    """'consent' is the odd one out: "(11) 'consent' of the data subject means"."""
    chunks = embed.chunks_for(ARTICLES[4])
    assert [c["id"] for c in chunks] == [f"4.{n}" for n in range(1, 27)]
    assert chunks[10]["text"].startswith("(11) 'consent' of the data subject means")


def test_chunking_loses_no_text():
    """Dropped text would simply never be found."""
    for number, article in ARTICLES.items():
        text = article["text"].removeprefix("For the purposes of this Regulation: ")
        chunked = " ".join(c["text"] for c in embed.chunks_for(article))
        assert chunked.split() == text.split(), f"Article {number} lost text"


def test_changing_the_model_invalidates_stored_vectors(monkeypatch):
    before = embed.fingerprint("x")
    monkeypatch.setattr(embed, "EMBEDDING_MODEL", "another-model")
    assert embed.fingerprint("x") != before
