"""Process-level synthetic raw-capture → derivation → detector → Postgres API test."""

import base64
import json
import os
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api.app import create_app
from app.core.config import Settings
from app.ingest.protocol import AdapterContext
from app.ingest.synthetic_adapters import SyntheticAlphaAdapter, SyntheticBetaAdapter
from tests.support import rows
from tests.support.contract import assert_conforms
from tests.support.db import connect

pytestmark = [
    pytest.mark.requires_services,
    pytest.mark.req("PROC-01", "IN-01", "DET-05", "SCAL-01", "PERF-02", level="foundation"),
]
BACKEND = Path(__file__).resolve().parents[2]


def _insert_fixture_configuration(conn):
    providers = []
    venues = []
    for slug, venue_slug, label in (
        ("synthetic-alpha-provider", "synthetic-alpha", "Alpha"),
        ("synthetic-beta-provider", "synthetic-beta", "Beta"),
    ):
        provider = conn.execute(
            "INSERT INTO providers(slug,display_name,domain) VALUES(%s,%s,%s) RETURNING id",
            (slug, label, f"{slug}.invalid"),
        ).fetchone()[0]
        venue = conn.execute(
            "INSERT INTO venues(provider_id,slug,display_name,failure_domain,b1_reference,created_at) "
            "VALUES(%s,%s,%s,%s,'synthetic-test-only',now()) RETURNING id",
            (provider, venue_slug, label, f"synthetic-{label.lower()}-domain"),
        ).fetchone()[0]
        providers.append(provider)
        venues.append(venue)
    event = conn.execute(
        "INSERT INTO events(slug,description,settlement_basis,created_at) "
        "VALUES('synthetic-process-event','Synthetic Process Match','regulation_time',now()) RETURNING id"
    ).fetchone()[0]
    outcomes = {}
    for ordinal, key in enumerate(("home", "away")):
        outcomes[key] = conn.execute(
            "INSERT INTO canonical_outcomes(event_id,slug,ordinal) VALUES(%s,%s,%s) RETURNING id",
            (event, key, ordinal),
        ).fetchone()[0]
    for venue in venues:
        market = conn.execute(
            "INSERT INTO provider_markets(venue_id,provider_market_key,event_id,mapping_version,mapping_state) "
            "VALUES(%s,'match-winner',%s,1,'mapped') RETURNING id",
            (venue, event),
        ).fetchone()[0]
        for provider_key, canonical_key in (("H", "home"), ("A", "away")):
            conn.execute(
                "INSERT INTO venue_outcome_map(provider_market_id,provider_outcome_key,canonical_outcome_id,event_id,mapping_version) "
                "VALUES(%s,%s,%s,%s,1)",
                (market, provider_key, outcomes[canonical_key], event),
            )
    return providers, venues, rows.new_session(conn, "planned")


def _capture(adapter, provider_id, venue_id, *, prices):
    context = AdapterContext(sport="football", competition="synthetic", event_id="process-match")
    responses = {}
    received_at = datetime.now(UTC).isoformat()
    market_body = json.dumps(
        {
            "event_key": "process-match",
            "markets": [
                {
                    "key": "match-winner",
                    "name": "Match Winner",
                    "outcomes": [
                        {"key": "H", "name": "Home", "price": prices[0]},
                        {"key": "A", "name": "Away", "price": prices[1]},
                    ],
                }
            ],
        },
        separators=(",", ":"),
    ).encode()
    for request in adapter.request_plan(context):
        body = market_body if request.kind == "bulk_quotes" else b"{}"
        responses[request.request_id] = {
            "status": 200,
            "received_at": received_at,
            "body_base64": base64.b64encode(body).decode("ascii"),
        }
    return {
        "adapter": "alpha" if isinstance(adapter, SyntheticAlphaAdapter) else "beta",
        "provider_id": provider_id,
        "venue_id": venue_id,
        "context": {"sport": "football", "competition": "synthetic", "event_id": "process-match"},
        "responses": responses,
    }


def _run_worker(module, env):
    result = subprocess.run(
        [sys.executable, "-m", module],
        cwd=BACKEND,
        env=env,
        capture_output=True,
        text=True,
        timeout=45,
        check=False,
    )
    assert result.returncode == 0, f"{module} failed:\n{result.stdout}\n{result.stderr}"
    assert "worker.start" in result.stdout
    return result.stdout


def test_ingest_and_detect_processes_publish_synthetic_discrepancy(database_at, tmp_path):
    url = database_at("head")
    with connect(url, autocommit=True) as conn:
        providers, venues, session_id = _insert_fixture_configuration(conn)
    plan = {
        "session_id": session_id,
        "mapping_version": 1,
        "captures": [
            _capture(
                SyntheticAlphaAdapter(), providers[0], venues[0], prices=("1.428571", "3.333333")
            ),
            _capture(SyntheticBetaAdapter(), providers[1], venues[1], prices=("2", "2")),
        ],
    }
    plan_path = tmp_path / "synthetic-plan.json"
    plan_path.write_text(json.dumps(plan), encoding="utf-8")
    env = {
        **os.environ,
        "EDGEWISE_ENVIRONMENT": "development",
        "EDGEWISE_DATABASE_URL": url,
        "EDGEWISE_BLOB_URI": str(tmp_path / "payloads"),
        "EDGEWISE_INGEST_MODE": "synthetic",
        "EDGEWISE_SYNTHETIC_PLAN": str(plan_path),
        "PYTHONUNBUFFERED": "1",
    }
    ingest_log = _run_worker("app.workers.ingest", env)
    completion = next(
        json.loads(line)
        for line in ingest_log.splitlines()
        if json.loads(line).get("event") == "worker.synthetic_derivation_complete"
    )
    derivation_id = completion["derivation_id"]

    with connect(url) as conn:
        assert (
            conn.execute(
                "SELECT state FROM collection_sessions WHERE id=%s", (session_id,)
            ).fetchone()[0]
            == "sealed"
        )
        assert (
            conn.execute(
                "SELECT count(*) FROM poll_responses WHERE session_id=%s", (session_id,)
            ).fetchone()[0]
            == 8
        )
        assert (
            conn.execute(
                "SELECT count(*) FROM market_snapshots WHERE derivation_id=%s", (derivation_id,)
            ).fetchone()[0]
            == 2
        )
        assert (
            conn.execute(
                "SELECT count(*) FROM derived_quotes q JOIN market_snapshots s ON s.id=q.market_snapshot_id "
                "WHERE s.derivation_id=%s",
                (derivation_id,),
            ).fetchone()[0]
            == 4
        )

    detect_env = {
        **env,
        "EDGEWISE_INGEST_MODE": "disabled",
        "EDGEWISE_DETECT_MODE": "synthetic",
        "EDGEWISE_DETECT_DERIVATION_ID": str(derivation_id),
    }
    _run_worker("app.workers.detect", detect_env)

    settings = Settings(
        _env_file=None,
        environment="development",
        database_url=url,
        auth_mode="disabled",
        discrepancy_reader="postgres",
    )
    with TestClient(create_app(settings, probes=[])) as client:
        page = client.get("/api/discrepancies?limit=10")
        assert_conforms("get", "/api/discrepancies", page)
        assert len(page.json()["items"]) == 1
        item = page.json()["items"][0]
        assert item["screening_label"] == "experimental"
        assert item["explanation_state"] == "not_requested"
        assert len(item["venues"]) == 2
        assert {venue["venue"] for venue in item["venues"]} == {
            "synthetic-alpha",
            "synthetic-beta",
        }
        detail = client.get(f"/api/discrepancies/{item['id']}")
        assert_conforms("get", "/api/discrepancies/{id}", detail)
