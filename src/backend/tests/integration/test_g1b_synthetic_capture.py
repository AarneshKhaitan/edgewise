"""Fixture-driven raw capture against the Wave 1 schema; no provider transport is used."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from app.ingest.payload_store import PayloadStore
from app.ingest.protocol import AdapterContext, RawResponse
from app.ingest.synthetic_adapters import SyntheticAlphaAdapter, SyntheticBetaAdapter
from app.ingest.synthetic_capture import capture_fixture_session, parse_captured_response
from tests.support import rows
from tests.support.db import connect

pytestmark = [
    pytest.mark.requires_services,
    pytest.mark.req("DATA-01", "BR-03", "BR-04", level="foundation"),
]

FIXTURE_ROOT = Path(__file__).parents[1] / "fixtures" / "wave2"
RECEIVED_AT = datetime(2026, 10, 10, 9, 0, tzinfo=UTC)


def _responses(adapter):
    plan = adapter.request_plan(AdapterContext("football", "cup"))
    fixture_name = (
        "synthetic_alpha_bulk_quotes.json"
        if isinstance(adapter, SyntheticAlphaAdapter)
        else "synthetic_beta_bulk_quotes.json"
    )
    bulk_bytes = (FIXTURE_ROOT / fixture_name).read_bytes()
    responses = {}
    for request in plan:
        body = (
            bulk_bytes
            if request.kind == "bulk_quotes"
            else json.dumps({"kind": request.kind, "events": []}, separators=(",", ":")).encode()
        )
        responses[request.request_id] = RawResponse(
            status=200,
            received_at=RECEIVED_AT,
            response_url=request.url,
            headers={"Content-Type": "application/json"},
            body=body,
        )
    return plan, responses


def _provider_and_venue(conn, adapter):
    provider_id = conn.execute(
        "INSERT INTO providers (slug, display_name, domain) VALUES (%s, %s, %s) RETURNING id",
        (adapter.provider_slug, adapter.provider_slug, "synthetic.invalid"),
    ).fetchone()[0]
    venue_id = conn.execute(
        "INSERT INTO venues (provider_id, slug, display_name, failure_domain, b1_reference, created_at) "
        "VALUES (%s, %s, %s, %s, %s, %s) RETURNING id",
        (
            provider_id,
            adapter.venue_slug,
            adapter.venue_slug,
            f"synthetic-{adapter.venue_slug}",
            "synthetic-test-only",
            RECEIVED_AT,
        ),
    ).fetchone()[0]
    return provider_id, venue_id


@pytest.mark.parametrize("adapter", [SyntheticAlphaAdapter(), SyntheticBetaAdapter()])
def test_fixture_capture_writes_raw_rows_seals_and_parses_retained_bytes(
    database_at, tmp_path, adapter
):
    url = database_at("head")
    store = PayloadStore(tmp_path / adapter.provider_slug)
    plan, responses = _responses(adapter)

    with connect(url, autocommit=True) as conn:
        session_id = rows.new_session(conn, "planned")
        provider_id, venue_id = _provider_and_venue(conn, adapter)
        captured = capture_fixture_session(
            conn,
            store,
            session_id=session_id,
            provider_id=provider_id,
            venue_id=venue_id,
            adapter=adapter,
            context=AdapterContext("football", "cup"),
            responses=responses,
        )

        assert (
            conn.execute(
                "SELECT state FROM collection_sessions WHERE id = %s", (session_id,)
            ).fetchone()[0]
            == "sealed"
        )
        counts = conn.execute(
            "SELECT (SELECT count(*) FROM poll_attempts WHERE session_id = %s), "
            "(SELECT count(*) FROM poll_attempt_results WHERE session_id = %s), "
            "(SELECT count(*) FROM poll_responses WHERE session_id = %s)",
            (session_id, session_id, session_id),
        ).fetchone()
        assert counts == (len(plan), len(plan), len(plan))

        parsed = []
        for item in captured:
            if item.request.kind == "bulk_quotes":
                parsed = parse_captured_response(conn, store, adapter=adapter, captured=item)
                raw_row = conn.execute(
                    "SELECT body_sha256, payload_ref, venue_id FROM poll_responses WHERE id = %s",
                    (item.response_id,),
                ).fetchone()
                retained = store.read(raw_row[1])
                assert rows.sha(retained) == raw_row[0]
                assert retained == responses[item.request.request_id].body
                assert raw_row[2] == venue_id
                assert parsed == parse_captured_response(
                    conn, store, adapter=adapter, captured=item
                )
        assert len(parsed) == 2
        assert all(market.outcomes for market in parsed)


def test_g1b_synthetic_capture_does_not_reopen_a_sealed_session(database_at, tmp_path):
    url = database_at("head")
    adapter = SyntheticAlphaAdapter()
    plan, responses = _responses(adapter)
    store = PayloadStore(tmp_path / "sealed")

    with connect(url, autocommit=True) as conn:
        session_id = rows.new_session(conn, "planned")
        provider_id, venue_id = _provider_and_venue(conn, adapter)
        capture_fixture_session(
            conn,
            store,
            session_id=session_id,
            provider_id=provider_id,
            venue_id=venue_id,
            adapter=adapter,
            context=AdapterContext("football", "cup"),
            responses=responses,
        )

        with pytest.raises(ValueError, match="planned or active session"):
            capture_fixture_session(
                conn,
                store,
                session_id=session_id,
                provider_id=provider_id,
                venue_id=venue_id,
                adapter=adapter,
                context=AdapterContext("football", "cup"),
                responses=responses,
            )
        assert conn.execute(
            "SELECT count(*) FROM poll_attempts WHERE session_id = %s", (session_id,)
        ).fetchone()[0] == len(plan)


def test_fixture_capture_rejects_a_provider_mismatch_without_starting_the_session(
    database_at, tmp_path
):
    url = database_at("head")
    adapter = SyntheticAlphaAdapter()
    _, responses = _responses(adapter)
    store = PayloadStore(tmp_path / "wrong-provider")

    with connect(url, autocommit=True) as conn:
        session_id = rows.new_session(conn, "planned")
        provider_id = conn.execute(
            "INSERT INTO providers (slug, display_name, domain) VALUES (%s, %s, %s) RETURNING id",
            ("unrelated-provider", "Unrelated", "unrelated.invalid"),
        ).fetchone()[0]
        venue_id = conn.execute(
            "INSERT INTO venues (provider_id, slug, display_name, failure_domain, b1_reference, created_at) "
            "VALUES (%s, %s, %s, %s, %s, %s) RETURNING id",
            (
                provider_id,
                "unrelated-venue",
                "Unrelated",
                "synthetic",
                "synthetic-test-only",
                RECEIVED_AT,
            ),
        ).fetchone()[0]
        with pytest.raises(ValueError, match="does not match"):
            capture_fixture_session(
                conn,
                store,
                session_id=session_id,
                provider_id=provider_id,
                venue_id=venue_id,
                adapter=adapter,
                context=AdapterContext("football", "cup"),
                responses=responses,
            )
        assert (
            conn.execute(
                "SELECT state FROM collection_sessions WHERE id = %s", (session_id,)
            ).fetchone()[0]
            == "planned"
        )
        assert (
            conn.execute(
                "SELECT count(*) FROM poll_attempts WHERE session_id = %s", (session_id,)
            ).fetchone()[0]
            == 0
        )
