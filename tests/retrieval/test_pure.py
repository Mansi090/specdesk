import pytest

from specdesk.retrieval.chunking import clause_chunks, fixed_chunks
from specdesk.retrieval.search import rrf


def test_fixed_chunks_overlap_and_cover_every_word() -> None:
    words = [str(i) for i in range(25)]
    pieces = [p.text.split() for p in fixed_chunks(" ".join(words), size=10, overlap=3)]
    assert pieces[0][-3:] == pieces[1][:3]
    assert {w for piece in pieces for w in piece} == set(words)


def test_fixed_chunks_reject_an_overlap_that_would_never_advance() -> None:
    with pytest.raises(ValueError):
        fixed_chunks("a b c", size=5, overlap=5)


def test_clause_chunks_split_at_headings_not_at_table_rows() -> None:
    filler = "word " * 30
    text = f"5.1 Tensile Strength\n{filler}\n3.5 0.04 0.10\n5.2 Hardness\n{filler}"
    pieces = clause_chunks(text)
    assert [p.clause for p in pieces] == ["5.1", "5.2"]
    assert "3.5 0.04 0.10" in pieces[0].text


def test_a_short_clause_is_joined_to_the_next() -> None:
    pieces = clause_chunks("6 TESTS\n6.1 Sampling\n" + "word " * 30)
    assert len(pieces) == 1
    assert pieces[0].clause == "6"


def test_a_long_clause_is_split_without_losing_words() -> None:
    pieces = clause_chunks(
        "7 Marking\n" + "\n".join(f"line{i} a b c" for i in range(50)), max_words=40
    )
    assert all(len(p.text.split()) <= 40 for p in pieces)
    assert sum(p.text.count("line") for p in pieces) == 50


def test_rrf_prefers_an_item_found_by_both_searches() -> None:
    scores = rrf([[1, 2], [3, 2]])
    assert max(scores, key=lambda i: scores[i]) == 2
    assert scores[1] == pytest.approx(1 / 61)
