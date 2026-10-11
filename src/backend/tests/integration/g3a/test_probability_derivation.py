"""Transform v2 persists probability observations with full quote fields and provenance."""

from datetime import UTC, datetime
from decimal import Decimal

import psycopg
import pytest

from app.ingest.derivation import (
    ParsedResponse,
    derive_enumerated_market,
    record_response_enumeration,
)
from app.ingest.protocol import ParsedMarket, ParsedOutcome
from tests.integration.g3a.test_0008_derivation_layer import _captured, _complete
from tests.support import rows
from tests.support.db import connect

pytestmark = [
    pytest.mark.requires_services,
    pytest.mark.req("VAL-01", "VAL-02", "DATA-04", level="foundation"),
]

MARKET = ParsedMarket(
    "cond-hold",
    "cond-hold",
    "Polymarket binary market",
    (
        ParsedOutcome("tok-yes", "Yes", "0.83", bid="0.83", ask="0.84", last="0.84", depth="120"),
        ParsedOutcome("tok-no", "No", "0.16", bid="0.16", ask="0.17", depth="40"),
    ),
    datetime(2026, 10, 11, 9, 30, tzinfo=UTC),
    "probability",
)


def _mapped(conn, venue_id):
    event_id = conn.execute(
        "INSERT INTO events (slug, description, settlement_basis, created_at) "
        "VALUES ('prob-event', 'synthetic binary', 'fomc_statement', %s) RETURNING id",
        (rows.T0,),
    ).fetchone()[0]
    ids = {
        slug: conn.execute(
            "INSERT INTO canonical_outcomes (event_id, slug, ordinal) VALUES (%s,%s,%s) RETURNING id",
            (event_id, slug, ordinal),
        ).fetchone()[0]
        for ordinal, slug in enumerate(("yes", "no"))
    }
    market_id = conn.execute(
        "INSERT INTO provider_markets (venue_id, provider_market_key, event_id, mapping_version, mapping_state) "
        "VALUES (%s, 'cond-hold', %s, 1, 'mapped') RETURNING id",
        (venue_id, event_id),
    ).fetchone()[0]
    for key, slug in (("tok-yes", "yes"), ("tok-no", "no")):
        conn.execute(
            "INSERT INTO venue_outcome_map "
            "(provider_market_id, provider_outcome_key, canonical_outcome_id, event_id, mapping_version) "
            "VALUES (%s,%s,%s,%s,1)",
            (market_id, key, ids[slug], event_id),
        )


def _derive(conn, transform_version):
    now = datetime(2026, 10, 11, 9, 31, tzinfo=UTC)
    sid, response_id, venue_id = _captured(conn)
    did = conn.execute(
        "INSERT INTO session_derivations "
        "(session_id, derivation_version, mode, mapping_version, transform_version, state, started_at) "
        "VALUES (%s, 1, 'batch', 1, %s, 'building', %s) RETURNING id",
        (sid, transform_version, rows.T0),
    ).fetchone()[0]
    record_response_enumeration(
        conn,
        derivation_id=did,
        session_id=sid,
        response_id=response_id,
        venue_id=venue_id,
        parser_version=1,
        parsed=ParsedResponse("derived", None, (MARKET,)),
        processed_at=now,
    )
    _mapped(conn, venue_id)
    result = derive_enumerated_market(
        conn,
        derivation_id=did,
        session_id=sid,
        response_id=response_id,
        venue_id=venue_id,
        market=MARKET,
        mapping_version=1,
        transform_version=transform_version,
        received_at=now,
        processed_at=now,
    )
    return did, result


def test_probability_market_derives_with_bid_ask_last_depth_and_transform_version(database_at):
    with connect(database_at("head"), autocommit=True) as conn:
        did, result = _derive(conn, 2)
        assert result == "derived"
        written = conn.execute(
            "SELECT co.slug, vo.price_format, vo.decimal_odds, vo.bid, vo.ask, vo.last, vo.depth, "
            "dq.raw_implied, dq.overround, dq.implied_probability, dq.transform_version, "
            "ms.transform_version, ms.ordering_basis "
            "FROM derived_quotes dq JOIN outcome_quotes oq USING (market_snapshot_id, canonical_outcome_id) "
            "JOIN canonical_outcomes co ON co.id = oq.canonical_outcome_id "
            "JOIN venue_observations vo ON vo.id = oq.venue_observation_id "
            "JOIN market_snapshots ms ON ms.id = dq.market_snapshot_id "
            "WHERE ms.derivation_id = %s ORDER BY co.slug",
            (did,),
        ).fetchall()
        assert written == [
            (
                "no",
                "probability",
                None,
                Decimal("0.160000"),
                Decimal("0.170000"),
                None,
                Decimal("40.000000"),
                Decimal("0.160000000000"),
                Decimal("0.990000000000"),
                Decimal("0.161616161616"),
                2,
                2,
                "provider_ts",
            ),
            (
                "yes",
                "probability",
                None,
                Decimal("0.830000"),
                Decimal("0.840000"),
                Decimal("0.840000"),
                Decimal("120.000000"),
                Decimal("0.830000000000"),
                Decimal("0.990000000000"),
                Decimal("0.838383838384"),
                2,
                2,
                "provider_ts",
            ),
        ]
        _complete(conn, did)


def test_transform_v1_records_probability_market_as_unsupported_not_derived(database_at):
    with connect(database_at("head"), autocommit=True) as conn:
        did, result = _derive(conn, 1)
        assert result == "unsupported_price_format"
        assert (
            conn.execute(
                "SELECT count(*) FROM market_snapshots WHERE derivation_id = %s", (did,)
            ).fetchone()[0]
            == 0
        )


def test_probability_observation_outside_bounds_is_refused_by_the_schema(database_at):
    with connect(database_at("head"), autocommit=True) as conn:
        _derive(conn, 2)
        row = conn.execute(
            "SELECT venue_id, provider_market_key, canonical_outcome_id, first_seen_response_id "
            "FROM venue_observations LIMIT 1"
        ).fetchone()
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute(
                "INSERT INTO venue_observations (venue_id, provider_market_key, canonical_outcome_id, "
                "provider_outcome_key, price_format, bid, quote_digest, observation_identity, "
                "first_seen_response_id, first_seen_at) "
                "VALUES (%s,%s,%s,'x','probability',1.5,%s,%s,%s,now())",
                (row[0], row[1], row[2], b"\x00" * 32, b"\x01" * 32, row[3]),
            )
