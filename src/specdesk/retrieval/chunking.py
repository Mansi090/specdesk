"""Two ways to cut a page into searchable pieces. The evals decide which is better."""

import re
from dataclasses import dataclass
from typing import Literal

Strategy = Literal["fixed", "clause"]
STRATEGIES: tuple[Strategy, ...] = ("fixed", "clause")

# A clause heading starts a line: "5.2 Tensile Strength", "7 SAMPLING", "A-3.1 Procedure".
# A capital must follow the number, so table rows such as "3.5 0.04 0.10" are not headings.
CLAUSE_HEADING = re.compile(r"^\s*((?:[A-Z]-)?\d{1,2}(?:\.\d{1,2}){0,3})\.?\s+(?=[A-Z][A-Za-z])")


@dataclass(frozen=True)
class Piece:
    text: str
    clause: str | None = None


def fixed_chunks(text: str, *, size: int = 180, overlap: int = 40) -> list[Piece]:
    """A sliding window of words. The overlap saves sentences that fall on a cut."""
    if not 0 <= overlap < size:
        raise ValueError("overlap must be at least 0 and smaller than size")
    words = text.split()
    pieces = []
    for start in range(0, len(words), size - overlap):
        pieces.append(Piece(" ".join(words[start : start + size])))
        if start + size >= len(words):
            break
    return pieces


def clause_chunks(text: str, *, max_words: int = 260, min_words: int = 25) -> list[Piece]:
    """Cut at clause headings and keep line breaks, so table rows stay readable.

    Short clauses are joined to the next one: a lone heading matches many queries
    but answers none.
    """
    sections: list[tuple[str | None, list[str]]] = [(None, [])]
    for line in text.splitlines():
        if not line.strip():
            continue
        heading = CLAUSE_HEADING.match(line)
        current = sections[-1][1]
        if heading and _count(current) >= min_words:
            sections.append((heading.group(1), []))
        elif heading and sections[-1][0] is None:
            sections[-1] = (heading.group(1), current)
        sections[-1][1].append(line.strip())

    pieces = []
    for clause, lines in sections:
        for part in _split_lines(lines, max_words):
            pieces.append(Piece(part, clause))
    return pieces


def chunk_page(text: str, strategy: Strategy) -> list[Piece]:
    return fixed_chunks(text) if strategy == "fixed" else clause_chunks(text)


def _count(lines: list[str]) -> int:
    return sum(len(line.split()) for line in lines)


def _split_lines(lines: list[str], max_words: int) -> list[str]:
    """Split a long clause between lines. One over-long line falls back to a word window."""
    parts: list[str] = []
    buffer: list[str] = []
    for line in lines:
        if len(line.split()) > max_words:
            if buffer:
                parts.append("\n".join(buffer))
                buffer = []
            parts.extend(p.text for p in fixed_chunks(line, size=max_words, overlap=0))
            continue
        if buffer and _count(buffer) + len(line.split()) > max_words:
            parts.append("\n".join(buffer))
            buffer = []
        buffer.append(line)
    if buffer:
        parts.append("\n".join(buffer))
    return parts
