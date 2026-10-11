"""Wave 2 session path end to end, with a SYNTHETIC replay transport (no provider data).

capture (mapping-driven instruments) → seal → batch derivation (transform v2, mapping v1) →
detector under the versioned policy → Postgres API. The synthetic Kalshi hold quote is set apart
from Polymarket's on purpose so the qualifying path is exercised; it is a labelled replay fixture,
never presented as a real discrepancy.
"""

import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api.app import create_app
from app.core.config import Settings
from app.ingest.capture_config import parse_capture_config
from app.ingest.controlled_mapping import load_controlled_mapping
from app.ingest.live_capture import run_concurrent_live_session
from app.ingest.live_policy import derive_policy
from app.ingest.live_runtime import _provider_runtimes
from app.ingest.live_session import (
    capture_config,
    derive_sealed_session,
    detector_config,
    run_detector,
    summarise,
)
from app.ingest.payload_store import PayloadStore
from app.ingest.protocol import RawResponse
from tests.support.contract import assert_conforms
from tests.support.db import connect

pytestmark = [
    pytest.mark.requires_services,
    pytest.mark.req("PROC-04", "PROC-05", "DET-01", "DET-05", "VAL-01", level="foundation"),
]

MAPPING = Path(__file__).resolve().parents[4] / "config" / "wave2" / "fomc-2026-10-mapping-v1.json"
# SYNTHETIC book levels keyed by bracket; YES and NO are separate books on both venues.
POLY = {"hold": (("0.83", "0.84"), ("0.16", "0.17")), "cut": (("0.01", "0.02"), ("0.97", "0.99"))}
POLY["hike"] = (("0.15", "0.16"), ("0.84", "0.85"))
KALSHI = {"H0": ([["0.90", "50"]], [["0.09", "40"]]), "H25": ([["0.15", "10"]], [["0.84", "9"]])}
KALSHI["C25"] = ([], [])  # empty book: recorded as an exclusion, never a quote


def _bracket(event_slug: str) -> str:
    return "hold" if event_slug.endswith("hold") else "cut" if "cut" in event_slug else "hike"


class SyntheticFomcTransport:
    def __init__(self, mapping):
        self.tokens = {}
        for market in mapping.document["provider_markets"]:
            if market["venue"] == "polymarket":
                for row in market["outcome_map"]:
                    side = 0 if row["canonical_outcome"] == "yes" else 1
                    self.tokens[row["provider_outcome_key"]] = (
                        market["provider_market_key"],
                        POLY[_bracket(market["event_slug"])][side],
                    )
        self.calls = 0

    def send(self, request):
        self.calls += 1
        now = datetime.now(UTC)
        if request.url.endswith("/books"):
            books = []
            for item in json.loads(request.body):
                market, (bid, ask) = self.tokens[item["token_id"]]
                books.append(
                    {
                        "market": market,
                        "asset_id": item["token_id"],
                        "timestamp": str(int(now.timestamp() * 1000)),
                        "bids": [{"price": bid, "size": "100"}],
                        "asks": [{"price": ask, "size": "100"}],
                    }
                )
            body = json.dumps(books).encode()
        else:
            ticker = request.url.split("/markets/")[1].split("/")[0]
            yes, no = KALSHI[ticker.rsplit("-", 1)[1]]
            body = json.dumps({"orderbook_fp": {"yes_dollars": yes, "no_dollars": no}}).encode()
        return RawResponse(200, now, request.url, {"content-type": "application/json"}, body)


def _policy():
    measurement = {
        "scope": {"interval_seconds": 1, "stop_reason": None},
        "providers": {
            p: {"requests": 40, "outcomes": {"http_ok": 40}, "latency_ms": {"n": 40, "p95": 300}}
            for p in ("polymarket", "kalshi")
        },
        "successful_poll_gaps_seconds": {
            p: {"n": 39, "p50": 30.0, "p95": 30.5, "max": 31.0} for p in ("polymarket", "kalshi")
        },
    }
    policy = derive_policy(
        measurement,
        measurement_ref="synthetic",
        measurement_sha256="0" * 64,
        mapping_path=str(MAPPING),
    )
    policy["values"]["poll_cadence_seconds"] = 1  # compressed SYNTHETIC replay cadence
    return policy


def test_bounded_session_path_capture_seal_derive_detect_and_api(database_at, tmp_path):
    url = database_at("head")
    mapping = load_controlled_mapping(MAPPING)
    policy = _policy()
    store = PayloadStore(tmp_path / "blobs")
    now = datetime.now(UTC)
    with connect(url, autocommit=True) as conn:
        session_id = conn.execute(
            "INSERT INTO collection_sessions (state, planned_start, planned_end) "
            "VALUES ('planned', %s, %s) RETURNING id",
            (now - timedelta(seconds=1), now + timedelta(seconds=2.5)),
        ).fetchone()[0]
    raw_config = capture_config(policy, str(MAPPING), session_id, 1)
    config = parse_capture_config(raw_config)
    transport = SyntheticFomcTransport(mapping)
    run_concurrent_live_session(
        url, store, config=config, runtimes=_provider_runtimes(url, config), transport=transport
    )
    derivation_id = derive_sealed_session(
        url, store, session_id=session_id, mapping=mapping, mapping_version=1
    )
    detected = run_detector(url, detector_config(policy, derivation_id))
    report = summarise(
        url,
        session_id=session_id,
        derivation_id=derivation_id,
        scope_id=detected["scope_id"],
        policy=policy,
    )

    assert report["session"]["state"] == "sealed"
    assert report["derivation"]["state"] == "complete"
    assert report["derivation"]["transform_version"] == 2
    assert report["derivation"]["response_status"]["empty_order_book"] >= 1
    assert report["venues"]["polymarket"]["snapshots"] >= 3
    assert report["venues"]["kalshi"]["snapshots"] >= 2
    decisions = report["detector"]["decisions"]
    assert (
        sum(decisions.values()) == detected["claimed"] == report["detector"]["checkpoint_last_seq"]
    )
    assert report["detector"]["processing_order_contiguous"] is True
    assert decisions.get("qualifying", 0) >= 1
    for found in report["detector"]["discrepancies"]:
        assert found["screening_label"] == "experimental"
        assert found["threshold_ref"] == policy["threshold_ref"]
        assert found["event"] == "fomc-2026-10-hold"
        assert Decimal(found["statistic"]) >= Decimal("0.05")
    # Every synthetic call was retained as raw evidence before derivation.
    assert transport.calls == sum(report["venues"][v]["responses"] for v in report["venues"])

    settings = Settings(
        _env_file=None,
        environment="development",
        database_url=url,
        auth_mode="disabled",
        discrepancy_reader="postgres",
        session_reader="postgres",
    )
    with TestClient(create_app(settings, probes=[])) as client:
        page = client.get("/api/discrepancies?limit=50")
        assert_conforms("get", "/api/discrepancies", page)
        items = page.json()["items"]
        assert items and all(item["screening_label"] == "experimental" for item in items)
        assert {venue["venue"] for venue in items[0]["venues"]} == {"polymarket", "kalshi"}
        session = client.get(f"/api/sessions/{session_id}")
        assert_conforms("get", "/api/sessions/{id}", session)


def test_policy_window_excludes_misaligned_comparisons(database_at, tmp_path):
    """With alignment tighter than the gap between venues, no comparison qualifies."""
    url = database_at("head")
    mapping = load_controlled_mapping(MAPPING)
    policy = _policy()
    store = PayloadStore(tmp_path / "blobs")
    now = datetime.now(UTC)
    with connect(url, autocommit=True) as conn:
        session_id = conn.execute(
            "INSERT INTO collection_sessions (state, planned_start, planned_end) "
            "VALUES ('planned', %s, %s) RETURNING id",
            (now - timedelta(seconds=1), now + timedelta(seconds=1.5)),
        ).fetchone()[0]
    config = parse_capture_config(capture_config(policy, str(MAPPING), session_id, 1))
    run_concurrent_live_session(
        url,
        store,
        config=config,
        runtimes=_provider_runtimes(url, config),
        transport=SyntheticFomcTransport(mapping),
    )
    derivation_id = derive_sealed_session(
        url, store, session_id=session_id, mapping=mapping, mapping_version=1
    )
    tight = detector_config(policy, derivation_id)
    from dataclasses import replace

    tight = replace(tight, alignment_seconds=Decimal("0.000001"), scope_key="tight-window")
    run_detector(url, tight)
    with connect(url, autocommit=True) as conn:
        decisions = dict(
            conn.execute(
                "SELECT di.decision, count(*) FROM detector_inputs di JOIN detector_scopes s "
                "ON s.id = di.scope_id WHERE s.scope_key='tight-window' AND s.derivation_id=%s "
                "GROUP BY 1",
                (derivation_id,),
            ).fetchall()
        )
        reasons = {
            r[0]
            for r in conn.execute(
                "SELECT di.decision_reason FROM detector_inputs di JOIN detector_scopes s "
                "ON s.id = di.scope_id WHERE s.scope_key='tight-window' AND s.derivation_id=%s",
                (derivation_id,),
            ).fetchall()
        }
    assert "qualifying" not in decisions
    assert "fewer than two venue observations within the freshness/alignment policy" in reasons
