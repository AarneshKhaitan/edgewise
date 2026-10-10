from decimal import Decimal

import pytest

from app.detector.statistic import evaluate_batch, evaluate_live

pytestmark = pytest.mark.req("DET-01", "DET-03", level="foundation")


@pytest.fixture
def shared_quotes():
    return [
        (7, 41, 1, 101, Decimal("0.70"), None, "2026-10-10T10:00:00Z"),
        (7, 41, 2, 102, Decimal("0.50"), None, "2026-10-10T10:00:01Z"),
    ]


def test_live_and_batch_consumers_have_d7_parity(shared_quotes):
    assert evaluate_live(shared_quotes, Decimal("0.05")) == evaluate_batch(
        shared_quotes, Decimal("0.05")
    )
    decision = evaluate_live(shared_quotes, Decimal("0.05"))
    assert decision.outcome == "qualifying"
    assert decision.best[0] == Decimal("0.20")


@pytest.mark.parametrize(
    ("quotes", "expected"),
    [
        ([], "insufficient_coverage"),
        ([(7, 41, 1, 101, Decimal(1), None, "now")], "detection_error"),
    ],
)
def test_pure_statistic_records_nonqualifying_outcomes(quotes, expected):
    assert evaluate_batch(quotes, Decimal("0.05")).outcome == expected
