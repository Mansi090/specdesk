"""Retrieval metrics, written by hand because they are short and worth understanding.

A result is a (document code, page) pair. Scoring pages, not chunks, keeps the two chunking
strategies comparable: they cut different chunks out of the same pages.
"""

from collections.abc import Sequence

Source = tuple[str, int]


def unique(sources: Sequence[Source]) -> list[Source]:
    """Keep the first place each page appears: several chunks can come from one page."""
    return list(dict.fromkeys(sources))


def hit_at_k(found: Sequence[Source], expected: set[Source], k: int) -> float:
    """1 if any page that answers the question is in the top k."""
    return float(any(s in expected for s in unique(found)[:k]))


def recall_at_k(found: Sequence[Source], expected: set[Source], k: int) -> float:
    """The share of the answering pages that are in the top k."""
    if not expected:
        raise ValueError("recall is undefined for a question with no answering page")
    return len(set(unique(found)[:k]) & expected) / len(expected)


def reciprocal_rank(found: Sequence[Source], expected: set[Source]) -> float:
    """1 / position of the first answering page: 1.0 for first place, 0.5 for second."""
    for position, source in enumerate(unique(found), start=1):
        if source in expected:
            return 1 / position
    return 0.0


def percentile(values: Sequence[float], p: float) -> float:
    """Nearest-rank percentile, so the answer is always a value that was measured."""
    if not values:
        raise ValueError("no values")
    ordered = sorted(values)
    rank = max(1, -(-len(ordered) * p // 100))
    return ordered[int(rank) - 1]
