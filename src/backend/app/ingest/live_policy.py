"""Derive the versioned Wave 2 live policy (B2 freshness, alignment, health) from G1 measurement.

G2 approved the *rule* that numeric values come from the measured distribution; this module is
that rule, applied mechanically to one immutable measurement report. It invents nothing: if the
measurement is incomplete or unhealthy it refuses rather than defaulting.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from pathlib import Path
from typing import Any

from app.ingest.controlled_mapping import load_controlled_mapping
from app.ingest.normalise import PROBABILITY_TRANSFORM_VERSION, TRANSFORMS

POLICY_ID = "wave2-live-policy"
POLICY_VERSION = 1
MIN_SUCCESSFUL_CYCLES = 30
MIN_SUCCESS_RATE = 0.9
# Provisional detector threshold carried unchanged from the configured Wave 2 detector: no
# calibration exists (B7 pending), so it is a screening reference, not a significance level.
PROVISIONAL_THRESHOLD = "0.05"
DETECTOR_METHOD = "cross-venue-range-v1"


class PolicyDerivationError(ValueError):
    """The measurement cannot support a policy value."""


def _round_up(value: float, step: int = 5) -> int:
    return int(math.ceil(value / step) * step)


def canonical_sha256(document: Any) -> str:
    return hashlib.sha256(
        json.dumps(document, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def derive_policy(
    measurement: dict[str, Any], *, measurement_ref: str, measurement_sha256: str, mapping_path: str
) -> dict[str, Any]:
    scope = measurement.get("scope") or {}
    if scope.get("stop_reason"):
        raise PolicyDerivationError(f"measurement stopped early: {scope['stop_reason']}")
    providers = measurement.get("providers") or {}
    gaps = measurement.get("successful_poll_gaps_seconds") or {}
    inputs: dict[str, Any] = {}
    for provider in ("polymarket", "kalshi"):
        summary = providers.get(provider) or {}
        requests = summary.get("requests", 0)
        ok = (summary.get("outcomes") or {}).get("http_ok", 0)
        if requests < MIN_SUCCESSFUL_CYCLES or ok < MIN_SUCCESSFUL_CYCLES:
            raise PolicyDerivationError(
                f"{provider}: fewer than {MIN_SUCCESSFUL_CYCLES} successful polls"
            )
        if ok / requests < MIN_SUCCESS_RATE:
            raise PolicyDerivationError(f"{provider}: success rate below {MIN_SUCCESS_RATE}")
        latency, gap = summary.get("latency_ms") or {}, gaps.get(provider) or {}
        if not latency.get("n") or not gap.get("n"):
            raise PolicyDerivationError(f"{provider}: latency or poll-gap distribution missing")
        inputs[provider] = {
            "requests": requests,
            "http_ok": ok,
            "latency_ms_p95": latency["p95"],
            "poll_gap_seconds_p50": gap["p50"],
            "poll_gap_seconds_p95": gap["p95"],
            "poll_gap_seconds_max": gap["max"],
        }

    latency_p95 = max(v["latency_ms_p95"] for v in inputs.values()) / 1000
    gap_p50 = min(v["poll_gap_seconds_p50"] for v in inputs.values())
    gap_p95 = max(v["poll_gap_seconds_p95"] for v in inputs.values())
    freshness = _round_up(gap_p95 + latency_p95)
    alignment = math.floor(gap_p50 / 2)
    if alignment < math.ceil(2 * latency_p95):
        raise PolicyDerivationError(
            "poll gap too small to separate same-cycle from adjacent quotes"
        )
    health_deadline = _round_up(2 * gap_p95 + latency_p95)

    mapping = load_controlled_mapping(mapping_path)
    policy = {
        "policy_id": POLICY_ID,
        "policy_version": POLICY_VERSION,
        "status": "derived under the G2-approved rule; values not separately signed off",
        "screening_label": "experimental",
        "values": {
            "poll_cadence_seconds": int(scope["interval_seconds"]),
            "freshness_seconds": freshness,
            "alignment_seconds": alignment,
            "health_deadline_seconds": health_deadline,
            "detector_threshold": PROVISIONAL_THRESHOLD,
        },
        "derivation": {
            "freshness_seconds": "ceil5(max p95 successful-poll gap + max p95 latency): a venue's "
            "latest quote stays usable until its next poll should have landed",
            "alignment_seconds": "floor(min p50 poll gap / 2): same-cycle quotes are within "
            "latency of each other, adjacent-cycle quotes about one gap apart; half a gap "
            "separates the two (refused if below 2 x p95 latency)",
            "health_deadline_seconds": "ceil5(2 x max p95 poll gap + max p95 latency): stale "
            "after two consecutive missed polls",
            "poll_cadence_seconds": "the measured interval (B11), unchanged",
            "detector_threshold": "provisional screening reference carried from the configured "
            "detector; no calibration or significance is claimed (B7 pending)",
            "inputs": {
                "latency_seconds_p95": latency_p95,
                "poll_gap_seconds_p50": gap_p50,
                "poll_gap_seconds_p95": gap_p95,
                "per_provider": inputs,
            },
        },
        "provenance": {
            "decision": "DECISIONS.md G2/B2 (2026-10-11)",
            "measurement_report": measurement_ref,
            "measurement_sha256": measurement_sha256,
            "mapping_artefact": "config/wave2/fomc-2026-10-mapping-v1.json",
            "mapping_version": mapping.mapping_version,
            "mapping_canonical_sha256": canonical_sha256(mapping.document),
            "transform_version": PROBABILITY_TRANSFORM_VERSION,
            "transform": TRANSFORMS[PROBABILITY_TRANSFORM_VERSION],
            "detector_method": DETECTOR_METHOD,
        },
    }
    policy["threshold_ref"] = f"{POLICY_ID}-v{POLICY_VERSION}@{canonical_sha256(policy)[:12]}"
    return policy


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Derive the Wave 2 live policy from G1 measurement"
    )
    parser.add_argument("--derive-policy", action="store_true")
    parser.add_argument("--measurement", type=Path, required=True)
    parser.add_argument("--mapping", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    if not args.derive_policy:
        raise SystemExit("select --derive-policy")
    if args.output.exists():
        raise SystemExit("policy output exists; a new policy needs a new version")
    raw = args.measurement.read_bytes()
    policy = derive_policy(
        json.loads(raw),
        measurement_ref=f"docs/testing/{args.measurement.name}",
        measurement_sha256=hashlib.sha256(raw).hexdigest(),
        mapping_path=args.mapping,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(policy, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(
        json.dumps(
            {
                "output": str(args.output),
                "threshold_ref": policy["threshold_ref"],
                **policy["values"],
            }
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
