"""Pure provisional detector statistic shared by streaming and batch consumers.

The absolute probability range is intentionally provisional: B7's approved statistic,
clipping, calibration and FDR family remain external gates. This function makes both
consumers deterministic and parity-testable; it does not imply B7 approval.
"""

from __future__ import annotations

from decimal import Decimal
from typing import NamedTuple


class Decision(NamedTuple):
    outcome: str
    reason: str | None
    best: tuple | None


def evaluate_cross_venue_range(rows, threshold: Decimal) -> Decision:
    """Evaluate rows shaped like ``(outcome,event,venue,snapshot,p,provider_ts,received_ts)``."""
    if any(row[4] is None or row[4] <= 0 or row[4] >= 1 for row in rows):
        return Decision("detection_error", "implied probability is outside (0,1)", None)
    outcomes: dict[int, list[tuple]] = {}
    for row in rows:
        outcomes.setdefault(row[0], []).append(row)
    best = None
    for outcome_id, quotes in outcomes.items():
        if len(quotes) < 2:
            continue
        low, high = min(quotes, key=lambda q: q[4]), max(quotes, key=lambda q: q[4])
        difference = high[4] - low[4]
        if best is None or difference > best[0]:
            best = (difference, outcome_id, low[1], [low, high])
    if best is None:
        return Decision("insufficient_coverage", "fewer than two venue observations", None)
    if best[0] >= threshold:
        return Decision("qualifying", None, best)
    return Decision("no_discrepancy", None, best)


def evaluate_live(rows, threshold: Decimal) -> Decision:
    """Streaming/live consumer entry point; deliberately delegates to the pure rule."""
    return evaluate_cross_venue_range(rows, threshold)


def evaluate_batch(rows, threshold: Decimal) -> Decision:
    """Batch/replay consumer entry point; deliberately delegates to the same pure rule."""
    return evaluate_cross_venue_range(rows, threshold)
