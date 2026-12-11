from __future__ import annotations

from gdpr_graphrag.retrieve import choose_neighbours


def cite(source, target, neighbour, score):
    return {"number": neighbour, "score": score, "source": source, "target": target,
            "quote": f"{source} cites {target}"}


def test_neighbours_are_ranked_by_the_question_not_by_how_often_they_are_cited():
    """Article 83 touches both seeds, but the question is closer to Article 46."""
    citations = [cite(83, 28, 83, 0.2), cite(83, 44, 83, 0.2), cite(28, 46, 46, 0.9)]
    neighbours, path = choose_neighbours(citations, limit=1)
    assert neighbours == {46: 0.9}
    assert path == [{"from": 28, "to": 46, "quote": "28 cites 46"}]


def test_the_path_keeps_the_direction_of_the_text():
    """Reached backwards from seed 28, but the regulation says 83 cites 28."""
    _, path = choose_neighbours([cite(83, 28, 83, 0.5)], limit=4)
    assert (path[0]["from"], path[0]["to"]) == (83, 28)
