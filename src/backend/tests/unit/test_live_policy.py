"""Live policy values are derived mechanically from the measurement, or refused."""

import copy
from pathlib import Path

import pytest

from app.ingest.live_policy import PolicyDerivationError, canonical_sha256, derive_policy

MAPPING = str(
    Path(__file__).resolve().parents[4] / "config" / "wave2" / "fomc-2026-10-mapping-v1.json"
)
MEASUREMENT = {
    "scope": {"interval_seconds": 30, "stop_reason": None},
    "providers": {
        "polymarket": {
            "requests": 56,
            "outcomes": {"http_ok": 56},
            "latency_ms": {"n": 56, "p95": 410},
        },
        "kalshi": {
            "requests": 56,
            "outcomes": {"http_ok": 55},
            "latency_ms": {"n": 56, "p95": 720},
        },
    },
    "successful_poll_gaps_seconds": {
        "polymarket": {"n": 55, "p50": 30.4, "p95": 31.2, "max": 33.0},
        "kalshi": {"n": 54, "p50": 30.6, "p95": 31.9, "max": 61.0},
    },
}


def _derive(measurement=MEASUREMENT):
    return derive_policy(
        measurement, measurement_ref="m.json", measurement_sha256="a" * 64, mapping_path=MAPPING
    )


def test_values_follow_the_documented_formulas():
    policy = _derive()
    assert policy["values"] == {
        "poll_cadence_seconds": 30,
        "freshness_seconds": 35,  # ceil5(31.9 + 0.72)
        "alignment_seconds": 15,  # floor(30.4 / 2)
        "health_deadline_seconds": 65,  # ceil5(2 * 31.9 + 0.72)
        "detector_threshold": "0.05",
    }
    assert policy["screening_label"] == "experimental"
    assert policy["provenance"]["transform_version"] == 2
    assert policy["provenance"]["measurement_sha256"] == "a" * 64


def test_threshold_ref_is_reproducible_from_the_policy_body():
    policy = _derive()
    body = {key: value for key, value in policy.items() if key != "threshold_ref"}
    assert policy["threshold_ref"] == f"wave2-live-policy-v1@{canonical_sha256(body)[:12]}"
    assert _derive()["threshold_ref"] == policy["threshold_ref"]


@pytest.mark.parametrize(
    "mutate",
    [
        lambda m: m["scope"].update(stop_reason="3 consecutive failed requests"),
        lambda m: m["providers"]["kalshi"].update(requests=6, outcomes={"http_ok": 6}),
        lambda m: m["providers"]["polymarket"].update(outcomes={"http_ok": 40}),
        lambda m: m["successful_poll_gaps_seconds"].pop("kalshi"),
        lambda m: m["successful_poll_gaps_seconds"]["polymarket"].update(p50=1.0),
    ],
    ids=["stopped-early", "too-few", "low-success", "missing-gaps", "gap-below-latency"],
)
def test_unsupported_measurements_are_refused_not_defaulted(mutate):
    measurement = copy.deepcopy(MEASUREMENT)
    mutate(measurement)
    with pytest.raises(PolicyDerivationError):
        _derive(measurement)
