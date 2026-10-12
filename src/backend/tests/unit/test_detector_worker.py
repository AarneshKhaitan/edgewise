from decimal import Decimal

from app.detector.worker import _evaluate


def _quote(outcome, venue, snapshot, value, event=10):
    return (outcome, event, venue, snapshot, Decimal(value), None, "2026-10-09T09:00:00Z")


def test_backlog_is_evaluated_in_consumption_order_not_latest_cache_order():
    # D-9: A=.70/B=.50 is consumed before later A=.50/B=.50. The first pair is retained.
    assert _evaluate([_quote(1, 1, 1, ".70")], Decimal(".05"))[0] == "insufficient_coverage"
    decision, _, evidence = _evaluate(
        [_quote(1, 1, 1, ".70"), _quote(1, 2, 2, ".50")], Decimal(".05")
    )
    assert decision == "qualifying" and evidence[0] == Decimal(".20")
    decision, _, evidence = _evaluate(
        [_quote(1, 1, 3, ".50"), _quote(1, 2, 2, ".50")], Decimal(".05")
    )
    assert decision == "no_discrepancy" and evidence[0] == 0


def test_detector_reports_insufficient_coverage_not_no_discrepancy():
    decision, reason, evidence = _evaluate([_quote(1, 1, 1, ".50")], Decimal(".05"))
    assert decision == "insufficient_coverage"
    assert reason and evidence is None


def test_out_of_domain_values_are_not_clamped_into_a_decision():
    # A malformed value is not a meaningful comparison; decision layer classifies it explicitly.
    decision, reason, evidence = _evaluate(
        [_quote(1, 1, 1, "1.2"), _quote(1, 2, 2, ".5")], Decimal(".05")
    )
    assert decision == "detection_error" and reason and evidence is None
