import pytest

from specdesk.evals.answers import passed

RIGHT, WRONG = ("IS 210:2009", 8), ("IS 1500:2005", 6)


@pytest.mark.parametrize(
    ("expected", "cited", "status", "result"),
    [
        ({RIGHT}, {RIGHT, WRONG}, "answered", True),
        ({RIGHT}, {WRONG}, "answered", False),
        ({RIGHT}, set(), "not_found", False),
        (set(), set(), "not_found", True),
        (set(), {WRONG}, "answered", False),  # invented an answer
    ],
)
def test_passed(expected, cited, status, result) -> None:
    assert passed(expected, cited, status) is result
