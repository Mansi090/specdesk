import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))
import review_questions as review


def test_a_changed_question_needs_a_new_review(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    row = {"id": "fact-01", "question": "Q?", "expected_answer": "370 MPa", "sources": []}
    golden = tmp_path / "golden.jsonl"
    golden.write_text(json.dumps(row))
    monkeypatch.setattr(review, "GOLDEN", golden)
    monkeypatch.setattr(review, "REVIEWS", tmp_path / "reviews.json")

    assert review.state()[0]["review"] is None
    review.save_review("fact-01", "wrong", " the page says 310 ")
    assert review.state()[0]["review"]["note"] == "the page says 310"
    golden.write_text(json.dumps({**row, "expected_answer": "310 MPa"}))
    assert review.state()[0]["review"] is None

    for question_id, verdict in (("nope", "correct"), ("fact-01", "maybe")):
        with pytest.raises(ValueError):
            review.save_review(question_id, verdict, "")
