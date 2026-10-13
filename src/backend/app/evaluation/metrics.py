"""The Wave 4 metrics, computed over one run's frozen case set (Build Plan §15, record §7.4).

Coverage and accuracy sit on orthogonal axes over the same cases:

* coverage — a supported attribution (one of the three categories) ÷ every case in the dataset.
  `unresolved`, `failed`, `deferred` and unfinished cases stay in the denominator (QP M3);
* accuracy — prediction equals reference ÷ every case with a scorable reference. Abstentions,
  failures and unfinished cases count as incorrect (QP M4); only `ambiguous` references are excluded;
* reference ambiguity — `ambiguous` references ÷ all reference cases (EVAL-04, record §7.3).
  An `unresolved` reference is a scorable label, never ambiguity (revision 2.12, row 17);
* model unresolved — cases whose outcome is `unresolved` ÷ all cases: the model's
  abstentions, reported on their own rather than folded into ambiguity.

An empty denominator is unavailable — a NULL value — never zero (OUT-03, EVAL-08). Closing-line
value is not computed in Wave 4 and is served unavailable with its reason (revision 2.12, 5).
These are reported figures with their denominators, not claims about the system (C-10).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from decimal import ROUND_HALF_EVEN, Decimal

METHOD_VERSION = "wave4-metrics-v1"
SUPPORTED = frozenset({"information_driven", "liquidity_driven", "stale_pricing"})
METRICS = ("coverage", "accuracy", "ambiguity", "model_unresolved")
CLV_REASON = "closing-line value is not computed in Wave 4"


@dataclass(frozen=True)
class Metric:
    name: str
    numerator: int
    denominator: int

    @property
    def value(self) -> Decimal | None:
        if self.denominator == 0:
            return None
        ratio = Decimal(self.numerator) / Decimal(self.denominator)
        return ratio.quantize(Decimal("0.000001"), rounding=ROUND_HALF_EVEN)


def compute(cases: Iterable[tuple[str, str | None]]) -> list[Metric]:
    """`cases` is (reference, outcome_class or None when the case never settled)."""
    cases = list(cases)
    scorable = [(ref, out) for ref, out in cases if ref != "ambiguous"]
    return [
        Metric("coverage", sum(out in SUPPORTED for _, out in cases), len(cases)),
        Metric("accuracy", sum(out == ref for ref, out in scorable), len(scorable)),
        Metric("ambiguity", sum(ref == "ambiguous" for ref, _ in cases), len(cases)),
        Metric("model_unresolved", sum(out == "unresolved" for _, out in cases), len(cases)),
    ]
