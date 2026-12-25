import pytest

from specdesk.evals.metrics import hit_at_k, percentile, recall_at_k, reciprocal_rank

A, B, C = ("IS 210", 1), ("IS 210", 2), ("IS 1865", 1)


def test_repeated_chunks_from_one_page_count_once() -> None:
    assert reciprocal_rank([A, A, A, B], {B}) == 0.5
    assert hit_at_k([A, A, B], {B}, k=2) == 1


def test_recall_is_the_share_of_answering_pages_found() -> None:
    assert recall_at_k([A, C], {A, B}, k=10) == 0.5
    assert recall_at_k([C, A], {A}, k=1) == 0


def test_a_miss_scores_zero_and_no_answer_is_an_error() -> None:
    assert reciprocal_rank([A], {B}) == 0
    with pytest.raises(ValueError):
        recall_at_k([A], set(), k=10)


def test_percentile_is_a_measured_value() -> None:
    assert percentile([10, 20, 30, 40], 50) == 20
    assert percentile([10, 20, 30, 40], 95) == 40
