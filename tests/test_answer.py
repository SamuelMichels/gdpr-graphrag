from __future__ import annotations

from types import SimpleNamespace

import pytest

from gdpr_graphrag import answer as mod
from gdpr_graphrag.answer import Draft, mentioned, ungrounded

ARTICLES = [{"number": 28, "title": "Processor", "text": "a code referred to in Article 40"}]
CONTEXT = {"articles": ARTICLES, "recitals": []}


def test_mentions_in_prose_are_read_including_lists():
    assert mentioned("Articles 44, 45 and 46(2)(c) apply; see Article 28(3).") == {28, 44, 45, 46}


@pytest.mark.parametrize("draft,problem", [
    (Draft(answerable=True, answer="Article 28 says so.", citations=[28]), set()),
    (Draft(answerable=True, answer="Article 28, via Article 40.", citations=[28]), set()),
    (Draft(answerable=True, answer="Article 28 says so.", citations=[28, 40]), {40}),
    (Draft(answerable=True, answer="Article 99 says so.", citations=[28]), {99}),
])
def test_only_retrieved_articles_can_support_an_answer(draft, problem):
    assert ungrounded(draft, ARTICLES) == problem


@pytest.mark.parametrize("draft,status", [
    (Draft(answerable=True, answer="Article 28.", citations=[28]), "answered"),
    (Draft(answerable=True, answer="Trust me.", citations=[]), "rejected_ungrounded"),
    (Draft(answerable=True, answer="Article 6.", citations=[6]), "rejected_ungrounded"),
    (Draft(answerable=False, answer="", citations=[]), "not_in_context"),
])
def test_a_refused_draft_never_leaks_its_text(monkeypatch, draft, status):
    monkeypatch.setattr(mod, "generate", lambda q, c, attempts: (draft, 10))
    result = mod.answer("q", CONTEXT)
    assert result["status"] == status
    assert (result["answer"] is not None) == (status == "answered")


def test_the_client_outlives_the_request(monkeypatch):
    """The SDK closes its connection when the client is garbage collected, so a client that
    is not held in a variable is gone before the request leaves."""
    class Client:
        def __init__(self):
            self.models = Models()

        def __del__(self):
            self.models.closed = True

    class Models:
        closed = False

        def generate_content(self, **kwargs):
            assert not self.closed, "client closed before the request"
            return SimpleNamespace(
                text='{"answerable": true, "answer": "Article 28.", "citations": [28]}',
                usage_metadata=None)

    monkeypatch.setattr(mod, "gemini", lambda attempts: Client())
    assert mod.generate("q", CONTEXT)[0].citations == [28]
