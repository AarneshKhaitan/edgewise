"""A valid empty order book is a distinct response-level exclusion (W2 §3.7, migration 0013)."""

from datetime import UTC, datetime

import psycopg
import pytest

from app.ingest.derivation import parse_retained_response, record_response_enumeration
from app.ingest.protocol import AdapterContext, RawResponse
from app.ingest.providers import KalshiAdapter
from tests.integration.g3a.test_0008_derivation_layer import _captured, _derivation
from tests.support import rows
from tests.support.db import connect

pytestmark = [
    pytest.mark.requires_services,
    pytest.mark.req("VAL-01", "DATA-04", level="foundation"),
]

EMPTY_BOOK = b'{"orderbook_fp":{"yes_dollars":[],"no_dollars":[]}}'


def _insert(conn, did, sid, response_id, reason):
    conn.execute(
        "INSERT INTO response_derivations "
        "(derivation_id, session_id, poll_response_id, status, exclusion_reason, processed_at) "
        "VALUES (%s, %s, %s, 'excluded', %s, %s)",
        (did, sid, response_id, reason, rows.T1),
    )


def test_retained_empty_kalshi_book_is_persisted_as_empty_order_book(database_at):
    url = database_at("0013_empty_order_book_exclusion")
    adapter = KalshiAdapter()
    request = adapter.request_plan(AdapterContext("", "", event_id="KX-EMPTY"))[0]
    with connect(url, autocommit=True) as conn:
        sid, response_id, venue_id = _captured(conn, body=EMPTY_BOOK)
        did = _derivation(conn, sid)
        retained_digest = conn.execute(
            "SELECT body_sha256 FROM poll_responses WHERE id = %s", (response_id,)
        ).fetchone()[0]
        assert bytes(retained_digest) == rows.sha(EMPTY_BOOK)
        parsed = parse_retained_response(
            adapter,
            request,
            RawResponse(200, datetime.now(UTC), request.url, {}, EMPTY_BOOK),
        )
        assert parsed.exclusion_reason == "empty_order_book"
        assert (
            record_response_enumeration(
                conn,
                derivation_id=did,
                session_id=sid,
                response_id=response_id,
                venue_id=venue_id,
                parser_version=1,
                parsed=parsed,
                processed_at=rows.T1,
            )
            == ()
        )
        stored = conn.execute(
            "SELECT status, exclusion_reason FROM response_derivations "
            "WHERE derivation_id = %s AND poll_response_id = %s",
            (did, response_id),
        ).fetchone()
        assert stored == ("excluded", "empty_order_book")


def test_reason_vocabulary_still_refuses_unknown_and_market_level_values(database_at):
    url = database_at("0013_empty_order_book_exclusion")
    with connect(url, autocommit=True) as conn:
        for reason in ("not_a_reason", "unmapped_market"):
            sid, response_id, _ = _captured(conn)
            did = _derivation(conn, sid)
            with pytest.raises(psycopg.errors.CheckViolation) as refused:
                _insert(conn, did, sid, response_id, reason)
            assert (
                refused.value.diag.constraint_name == "response_derivations_exclusion_reason_check"
            )
        sid, response_id, _ = _captured(conn)
        _insert(conn, _derivation(conn, sid), sid, response_id, "malformed_payload")


def test_empty_order_book_is_refused_before_0013(database_at):
    url = database_at("0012_http_response_evidence")
    with connect(url, autocommit=True) as conn:
        sid, response_id, _ = _captured(conn)
        did = _derivation(conn, sid)
        with pytest.raises(psycopg.errors.CheckViolation):
            _insert(conn, did, sid, response_id, "empty_order_book")
