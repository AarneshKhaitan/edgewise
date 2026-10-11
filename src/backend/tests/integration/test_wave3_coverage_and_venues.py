"""Wave 3 MR-C: coverage diagnosis (C-1, C-2), the venue claim lint (V-2) and isolation over the
full approved venue set (R-3, extending Wave 2's concurrent-loop isolation)."""

import json
import re
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from app.diagnostics.coverage import SWEEP_SECONDS, diagnose
from tests.support.db import connect

ROOT = Path(__file__).resolve().parents[4]
LIVE_POLICY = ROOT / "config" / "wave2" / "live-policy-v1.json"


def _sealed_synthetic_session(url, tmp_path):
    """A SYNTHETIC session through the real capture -> seal -> derive -> detect path."""
    from app.ingest.capture_config import parse_capture_config
    from app.ingest.controlled_mapping import load_controlled_mapping
    from app.ingest.live_capture import run_concurrent_live_session
    from app.ingest.live_runtime import _provider_runtimes
    from app.ingest.live_session import (
        capture_config,
        derive_sealed_session,
        detector_config,
        run_detector,
    )
    from app.ingest.payload_store import PayloadStore
    from tests.integration.test_wave2_live_session import MAPPING, SyntheticFomcTransport, _policy

    mapping, policy, store = (
        load_controlled_mapping(MAPPING),
        _policy(),
        PayloadStore(tmp_path / "b"),
    )
    now = datetime.now(UTC)
    with connect(url, autocommit=True) as conn:
        session_id = conn.execute(
            "INSERT INTO collection_sessions (state, planned_start, planned_end) "
            "VALUES ('planned', %s, %s) RETURNING id",
            (now - timedelta(seconds=1), now + timedelta(seconds=2.5)),
        ).fetchone()[0]
    config = parse_capture_config(capture_config(policy, str(MAPPING), session_id, 1))
    run_concurrent_live_session(
        url,
        store,
        config=config,
        runtimes=_provider_runtimes(url, config),
        transport=SyntheticFomcTransport(mapping),
    )
    derivation = derive_sealed_session(
        url, store, session_id=session_id, mapping=mapping, mapping_version=1
    )
    scope = run_detector(url, detector_config(policy, derivation))["scope_id"]
    return session_id, derivation, scope


@pytest.mark.requires_services
@pytest.mark.req("DET-01", "VAL-02", level="foundation")
def test_c1_c2_four_measurements_are_recorded_and_nothing_is_tuned(database_at, tmp_path):
    url = database_at("head")
    session_id, derivation_id, scope_id = _sealed_synthetic_session(url, tmp_path)
    values = json.loads(LIVE_POLICY.read_text(encoding="utf-8"))["values"]
    with connect(url) as conn, conn.transaction():
        report = diagnose(
            conn,
            session_id=session_id,
            derivation_id=derivation_id,
            scope_id=scope_id,
            alignment_s=values["alignment_seconds"],
            freshness_s=values["freshness_seconds"],
        )
        with pytest.raises(Exception, match="read-only"):
            conn.execute(
                "UPDATE collection_sessions SET failure_reason = 'x' WHERE id = %s", (session_id,)
            )
    for key in ("C-H1", "C-H2", "C-H3", "C-H4"):
        assert report[key]["hypothesis"]
    assert report["C-H1"]["per_venue"]["kalshi"]["with_provider_ts"] == 0
    assert report["C-H2"]["sensitivity_reported_not_adopted"].keys() == {
        f"{w}s" for w in SWEEP_SECONDS
    }
    assert report["C-H2"]["approved_alignment_seconds_unchanged"] == 15
    assert report["C-H4"]["per_venue"]["polymarket"]["markets_per_response"] == 3.0
    assert report["provider_calls"] == 0 and report["tuning_applied"] is False


def test_c2_the_approved_policy_constants_are_unchanged():
    """The sweep is reported, not adopted: B2's values stay as approved on 11 Oct 2026."""
    values = json.loads(LIVE_POLICY.read_text(encoding="utf-8"))["values"]
    assert (values["alignment_seconds"], values["freshness_seconds"]) == (15, 70)
    assert values["health_deadline_seconds"] == 140
    assert values["detector_threshold"] == "0.05"


# --- V-2: no surface claims three venues unless V-1 closed as outcome A ----------------------------------

THREE_VENUES = re.compile(
    r"\b(three|3)[- ](?:independent )?(?:comparable )?venues?\b", re.IGNORECASE
)
# Records that discuss the requirement itself, or the decision, are not claims.
ALLOWED = {
    "docs/testing/WAVE-02-ACCEPTANCE.md",
    "docs/testing/WAVE-03-ACCEPTANCE.md",
    "docs/quality/DECISIONS.md",
    "docs/quality/CR-WAVE3-SCAL-01-PERF-02.md",
    "docs/testing/WAVE-02-EXIT-EVIDENCE.md",
    "docs/testing/G1-EVIDENCE-FOMC-2026-10.md",
    "docs/design/EDGEWISE_Build_Plan.md",
}
SURFACES = ("src/frontend/src", "docs/api", "docs/testing", "config")


def _outcome_a_closed() -> bool:
    decisions = (ROOT / "docs" / "quality" / "DECISIONS.md").read_text(encoding="utf-8")
    return "V-1 closed as outcome A" in decisions


@pytest.mark.req("SCAL-01", "PERF-02", level="foundation")
def test_v2_no_test_report_dashboard_or_demo_claims_three_venues():
    if _outcome_a_closed():
        pytest.skip("V-1 closed as outcome A: three venues may be claimed")
    tracked = subprocess.run(
        ["git", "ls-files", *SURFACES], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout.split()
    claims = [
        f"{path}: {match.group(0)}"
        for path in tracked
        if path not in ALLOWED and Path(path).suffix in {".md", ".json", ".ts", ".tsx", ".yaml"}
        for match in THREE_VENUES.finditer(
            (ROOT / path).read_text(encoding="utf-8", errors="ignore")
        )
    ]
    assert claims == [], claims


def test_v2_the_lint_catches_a_claim():
    assert THREE_VENUES.search("The demo shows three venues comparing FOMC brackets")
    assert THREE_VENUES.search("a 3-venue session")
    assert not THREE_VENUES.search("two venues, Polymarket and Kalshi")


# --- R-3: PROC-01 isolation for the full approved venue set ------------------------------------------------


class _OneVenueFails:
    """SYNTHETIC: the named approved venue times out on every request; the other is unaffected."""

    def __init__(self, inner, failing: str):
        self.inner, self.failing, self.calls = inner, failing, {"kalshi": 0, "polymarket": 0}

    def send(self, request):
        venue = "kalshi" if "kalshi" in request.url else "polymarket"
        self.calls[venue] += 1
        if venue == self.failing:
            raise TimeoutError
        return self.inner.send(request)


@pytest.mark.requires_services
@pytest.mark.req("PROC-01", "IN-01", level="foundation")
@pytest.mark.parametrize("failing", ["kalshi", "polymarket"])
def test_r3_one_approved_venue_failing_does_not_block_the_other(database_at, tmp_path, failing):
    from app.ingest.capture_config import parse_capture_config
    from app.ingest.controlled_mapping import load_controlled_mapping
    from app.ingest.live_capture import run_concurrent_live_session
    from app.ingest.live_runtime import _provider_runtimes
    from app.ingest.live_session import capture_config
    from app.ingest.payload_store import PayloadStore
    from tests.integration.test_wave2_live_session import MAPPING, SyntheticFomcTransport, _policy

    url = database_at("head")
    now = datetime.now(UTC)
    with connect(url, autocommit=True) as conn:
        session_id = conn.execute(
            "INSERT INTO collection_sessions (state, planned_start, planned_end) "
            "VALUES ('planned', %s, %s) RETURNING id",
            (now - timedelta(seconds=1), now + timedelta(seconds=2.5)),
        ).fetchone()[0]
    raw = capture_config(_policy(), str(MAPPING), session_id, 1)
    raw["max_retries_per_request"] = 0
    config = parse_capture_config(raw)
    transport = _OneVenueFails(SyntheticFomcTransport(load_controlled_mapping(MAPPING)), failing)
    run_concurrent_live_session(
        url,
        PayloadStore(tmp_path / "blobs"),
        config=config,
        runtimes=_provider_runtimes(url, config),
        transport=transport,
    )
    survivor = "polymarket" if failing == "kalshi" else "kalshi"
    with connect(url, autocommit=True) as conn:
        counts = {
            slug: (attempts, responses, failures)
            for slug, attempts, responses, failures in conn.execute(
                "SELECT v.slug, c.attempts, c.responses, c.failed_results FROM venue_capture_counts c "
                "JOIN venues v ON v.id=c.venue_id WHERE c.session_id=%s",
                (session_id,),
            ).fetchall()
        }
        state = conn.execute(
            "SELECT state FROM collection_sessions WHERE id=%s", (session_id,)
        ).fetchone()[0]
    assert state == "sealed"
    attempts, responses, failures = counts[failing]
    assert attempts > 0 and responses == 0 and failures == attempts
    attempts, responses, failures = counts[survivor]
    assert attempts > 0 and responses == attempts and failures == 0


@pytest.mark.requires_services
@pytest.mark.req("DET-02", "PROC-03", level="foundation")
def test_the_live_session_path_finalizes_its_scope_and_reports_wave3_state(database_at, tmp_path):
    from app.detector.episodes import finalize_scope
    from app.ingest.live_session import wave3_summary

    url = database_at("head")
    _, _, scope_id = _sealed_synthetic_session(url, tmp_path)
    with connect(url) as conn, conn.transaction():
        finalize_scope(conn, scope_id=scope_id, stamp=datetime.now(UTC))
    summary = wave3_summary(url, scope_id=scope_id)
    # SYNTHETIC divergence on the hold bracket opened an episode; finalization closes it as
    # processing-ended, never as a resolution.
    hold = [e for e in summary["episodes"] if e["event"] == "fomc-2026-10-hold"]
    assert hold and all(e["state"] == "closed" for e in summary["episodes"])
    assert {e["close_reason"] for e in summary["episodes"]} <= {
        "scope_finalized",
        "below_threshold_three_cycles",
    }
    assert all(e["revisions"] == 1 for e in summary["episodes"])
    assert summary["finalization"]["episodes_closed"] >= 1
    assert set(summary["feed_health"]) == {"kalshi", "polymarket"}
