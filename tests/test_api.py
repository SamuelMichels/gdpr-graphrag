from __future__ import annotations

from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from gdpr_graphrag import api

CONTEXT = {
    "articles": [{"number": 28, "title": "Processor", "text": "long text", "score": 0.9,
                  "found_by": "vector"}],
    "path": [{"from": 28, "to": 46, "quote": "referred to in Article 46"}],
    "recitals": [{"number": 81, "text": "long text", "score": 0.8, "articles": [28]}],
}


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(api.GraphDatabase, "driver", MagicMock())
    monkeypatch.setattr(api, "embed_texts", lambda texts: [[0.0]])
    monkeypatch.setattr(api, "retrieve", lambda session, vector: CONTEXT)
    monkeypatch.setattr(api, "answer", lambda q, c: {
        "status": "answered", "answer": "Article 28.", "citations": [28], "tokens": 7})
    with TestClient(api.app) as c:
        yield c


def test_the_answer_comes_with_its_path(client):
    body = client.post("/ask", json={"question": "What must a processor do?"}).json()
    assert body["citations"] == [28]
    assert body["path"] == [{"from": 28, "to": 46, "quote": "referred to in Article 46"}]
    assert body["recitals"][0]["score"] == 0.8
    assert body["trace"]["tokens"] == 7


def test_bad_input_is_refused_before_any_paid_call(client):
    assert client.post("/ask", json={"question": "x" * 501}).status_code == 422


def test_a_failing_dependency_is_a_503_without_internals(client, monkeypatch):
    def boom(texts):
        raise RuntimeError("secret detail")
    monkeypatch.setattr(api, "embed_texts", boom)
    response = client.post("/ask", json={"question": "What must a processor do?"})
    assert response.status_code == 503
    assert "secret" not in response.text
