"""Derivation schemas and independent completion predicates (W2 §§3.4–3.5)."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from decimal import ROUND_HALF_EVEN, Decimal
from pathlib import Path
from threading import Barrier

import psycopg
import pytest

from app.ingest.derivation import (
    ParsedResponse,
    derive_enumerated_market,
    parse_retained_response,
    record_response_enumeration,
)
from app.ingest.identity import observation_identity_v2, quote_digest_v2
from app.ingest.protocol import AdapterContext, ParsedMarket, ParsedOutcome, RawResponse
from app.ingest.providers import OddsApiAdapter
from app.ingest.synthetic_adapters import SyntheticAlphaAdapter
from tests.support import rows
from tests.support.db import connect

pytestmark = [
    pytest.mark.requires_services,
    pytest.mark.req(
        "DATA-01", "VAL-01", "VAL-02", "VAL-04", "DATA-04", "IN-01", level="foundation"
    ),
]

REV = "0009_derivation_guards"
REFUSED = (psycopg.errors.CheckViolation, psycopg.errors.ObjectNotInPrerequisiteState)


def _captured(conn, *, seal=True, body=b"synthetic-retained-body"):
    sid = rows.new_session(conn, "active")
    provider_id = rows.new_provider(conn)
    attempt_id = rows.new_attempt(conn, sid, provider_id)
    rows.new_result(conn, attempt_id, sid, "ok")
    response_id = rows.new_response(conn, attempt_id, sid, body)
    venue_id = conn.execute(
        "SELECT venue_id FROM poll_responses WHERE id = %s", (response_id,)
    ).fetchone()[0]
    if seal:
        rows.advance(conn, sid, "closing")
        rows.advance(conn, sid, "draining")
        rows.advance(conn, sid, "sealed")
    return sid, response_id, venue_id


def _derivation(conn, sid, *, mode="batch", version=1, mapping_version=1, identity_version=None):
    if identity_version is None:
        query = (
            "INSERT INTO session_derivations "
            "(session_id, derivation_version, mode, mapping_version, transform_version, state, started_at) "
            "VALUES (%s, %s, %s, %s, 1, 'building', %s) RETURNING id"
        )
        params = (sid, version, mode, mapping_version, rows.T0)
    else:
        query = (
            "INSERT INTO session_derivations "
            "(session_id, derivation_version, mode, mapping_version, transform_version, "
            "identity_version, state, started_at) "
            "VALUES (%s, %s, %s, %s, 1, %s, 'building', %s) RETURNING id"
        )
        params = (sid, version, mode, mapping_version, identity_version, rows.T0)
    return conn.execute(
        query,
        params,
    ).fetchone()[0]


def _response_accounting(conn, derivation_id, sid, response_id, *, status="excluded"):
    reason = "malformed_payload" if status == "excluded" else None
    conn.execute(
        "INSERT INTO response_derivations "
        "(derivation_id, session_id, poll_response_id, status, exclusion_reason, processed_at) "
        "VALUES (%s, %s, %s, %s, %s, %s)",
        (derivation_id, sid, response_id, status, reason, rows.T1),
    )


def _complete(conn, derivation_id):
    conn.execute(
        "UPDATE session_derivations SET state = 'complete', settled_at = %s WHERE id = %s",
        (rows.T2, derivation_id),
    )


def _race(url, first, second):
    barrier = Barrier(2)

    def run(action):
        try:
            with connect(url) as conn, conn.transaction():
                barrier.wait(timeout=10)
                action(conn)
            return "accepted"
        except REFUSED:
            return "refused"

    with ThreadPoolExecutor(max_workers=2) as pool:
        left = pool.submit(run, first)
        right = pool.submit(run, second)
        return left.result(timeout=30), right.result(timeout=30)


def _mapped_snapshot(
    conn, *, derivation_version=1, response_body=b"snapshot-response", second_response=False
):
    sid = rows.new_session(conn, "active")
    provider_id = rows.new_provider(conn)
    attempt_id = rows.new_attempt(conn, sid, provider_id)
    rows.new_result(conn, attempt_id, sid, "ok")
    response_id = rows.new_response(conn, attempt_id, sid, response_body)
    venue_id = conn.execute(
        "SELECT venue_id FROM poll_responses WHERE id = %s", (response_id,)
    ).fetchone()[0]
    if second_response:
        second_attempt = rows.new_attempt(conn, sid, provider_id)
        rows.new_result(conn, second_attempt, sid, "ok")
        rows.new_response(conn, second_attempt, sid, b"second retained response")
    rows.advance(conn, sid, "closing")
    rows.advance(conn, sid, "draining")
    rows.advance(conn, sid, "sealed")
    did = _derivation(conn, sid, version=derivation_version)
    conn.execute(
        "INSERT INTO response_derivations "
        "(derivation_id, session_id, poll_response_id, status, processed_at) "
        "VALUES (%s, %s, %s, 'derived', %s)",
        (did, sid, response_id, rows.T1),
    )
    event_id = conn.execute(
        "INSERT INTO events (slug, description, settlement_basis, created_at) "
        "VALUES (%s, 'synthetic test event', 'regulation_time', %s) RETURNING id",
        (f"event-{sid}", rows.T0),
    ).fetchone()[0]
    outcome_ids = {}
    for ordinal, key in enumerate(("home", "away")):
        outcome_ids[key] = conn.execute(
            "INSERT INTO canonical_outcomes (event_id, slug, ordinal) VALUES (%s, %s, %s) RETURNING id",
            (event_id, key, ordinal),
        ).fetchone()[0]
    market_id = conn.execute(
        "INSERT INTO provider_markets (venue_id, provider_market_key, event_id, mapping_version, mapping_state) "
        "VALUES (%s, 'match-winner', %s, 1, 'mapped') RETURNING id",
        (venue_id, event_id),
    ).fetchone()[0]
    for provider_key, canonical_key in (("H", "home"), ("A", "away")):
        conn.execute(
            "INSERT INTO venue_outcome_map "
            "(provider_market_id, provider_outcome_key, canonical_outcome_id, event_id, mapping_version) "
            "VALUES (%s, %s, %s, %s, 1)",
            (market_id, provider_key, outcome_ids[canonical_key], event_id),
        )
    conn.execute(
        "INSERT INTO response_markets "
        "(derivation_id, poll_response_id, provider_market_key, venue_id, parser_version, enumerated_at, is_resp_derived) "
        "VALUES (%s, %s, 'match-winner', %s, 1, %s, true)",
        (did, response_id, venue_id, rows.T1),
    )
    conn.execute(
        "INSERT INTO market_derivations "
        "(derivation_id, poll_response_id, provider_market_id, provider_market_key, venue_id, status, processed_at, is_resp_derived) "
        "VALUES (%s, %s, %s, 'match-winner', %s, 'derived', %s, true)",
        (did, response_id, market_id, venue_id, rows.T1),
    )
    snapshot_id = conn.execute(
        "INSERT INTO market_snapshots "
        "(derivation_id, session_id, poll_response_id, provider_market_id, venue_id, provider_market_key, "
        "event_id, mapping_version, transform_version, is_derived, received_ts, provider_ts, ordering_basis, "
        "outcome_set_state, exclusion_reason) "
        "VALUES (%s, %s, %s, %s, %s, 'match-winner', %s, 1, 1, true, %s, NULL, 'received_ts', 'complete', NULL) RETURNING id",
        (did, sid, response_id, market_id, venue_id, event_id, rows.T1),
    ).fetchone()[0]
    return sid, response_id, venue_id, did, event_id, market_id, outcome_ids, snapshot_id


def _another_venue(conn):
    provider_id = rows.new_provider(conn)
    return conn.execute("SELECT id FROM venues WHERE provider_id = %s", (provider_id,)).fetchone()[
        0
    ]


def _second_snapshot(conn, data, *, transform_version=1):
    sid, response_id, venue_id, derivation_id, event_id, market_id, outcome_ids, _ = data
    second_response = conn.execute(
        "SELECT id FROM poll_responses WHERE session_id=%s AND id<>%s ORDER BY id LIMIT 1",
        (sid, response_id),
    ).fetchone()[0]
    conn.execute(
        "INSERT INTO response_derivations(derivation_id,session_id,poll_response_id,status,processed_at) "
        "VALUES(%s,%s,%s,'derived',%s)",
        (derivation_id, sid, second_response, rows.T1),
    )
    conn.execute(
        "INSERT INTO response_markets(derivation_id,poll_response_id,provider_market_key,venue_id,parser_version,enumerated_at,is_resp_derived) "
        "VALUES(%s,%s,'match-winner',%s,1,%s,true)",
        (derivation_id, second_response, venue_id, rows.T1),
    )
    conn.execute(
        "INSERT INTO market_derivations(derivation_id,poll_response_id,provider_market_id,provider_market_key,venue_id,status,processed_at,is_resp_derived) "
        "VALUES(%s,%s,%s,'match-winner',%s,'derived',%s,true)",
        (derivation_id, second_response, market_id, venue_id, rows.T1),
    )
    snapshot_id = conn.execute(
        "INSERT INTO market_snapshots(derivation_id,session_id,poll_response_id,provider_market_id,venue_id,provider_market_key,event_id,mapping_version,transform_version,is_derived,received_ts,provider_ts,ordering_basis,outcome_set_state,exclusion_reason) "
        "VALUES(%s,%s,%s,%s,%s,'match-winner',%s,1,%s,true,%s,NULL,'received_ts','complete',NULL) RETURNING id",
        (
            derivation_id,
            sid,
            second_response,
            market_id,
            venue_id,
            event_id,
            transform_version,
            rows.T2,
        ),
    ).fetchone()[0]
    return (
        sid,
        second_response,
        venue_id,
        derivation_id,
        event_id,
        market_id,
        outcome_ids,
        snapshot_id,
    )


@pytest.mark.requires_services
def test_multi_event_odds_response_enumerates_and_derives_without_key_collision(database_at):
    """Repeated bookmaker/market/outcome names remain distinct across event IDs."""
    import json

    url = database_at(REV)
    body = json.dumps(
        [
            {
                "id": event_key,
                "bookmakers": [
                    {
                        "key": "same-book",
                        "last_update": "2026-10-09T08:15:00Z",
                        "markets": [
                            {
                                "key": "h2h",
                                "outcomes": [
                                    {"name": "Home", "price": 1.8},
                                    {"name": "Away", "price": 2.1},
                                ],
                            }
                        ],
                    }
                ],
            }
            for event_key in ("provider-event-a", "provider-event-b")
        ]
    ).encode()
    adapter = OddsApiAdapter(sport="soccer_epl")
    request = adapter.request_plan(AdapterContext("", ""))[0]
    response = RawResponse(200, datetime.now(UTC), "https://safe.invalid", {}, body)

    with connect(url, autocommit=True) as conn:
        sid, response_id, venue_id = _captured(conn, seal=False, body=body)
        did = _derivation(conn, sid, mode="batch")
        parsed = parse_retained_response(adapter, request, response)
        assert parsed.status == "derived"
        keys = record_response_enumeration(
            conn,
            derivation_id=did,
            session_id=sid,
            response_id=response_id,
            venue_id=venue_id,
            parser_version=1,
            parsed=parsed,
            processed_at=datetime.now(UTC),
        )
        assert len(keys) == len(set(keys)) == 2

        for market in parsed.markets:
            event_id = conn.execute(
                "INSERT INTO events (slug, description, settlement_basis, created_at) "
                "VALUES (%s, 'multi-event fixture', 'regulation_time', %s) RETURNING id",
                (market.provider_event_key, rows.T0),
            ).fetchone()[0]
            provider_market_id = conn.execute(
                "INSERT INTO provider_markets "
                "(venue_id, provider_market_key, event_id, mapping_version, mapping_state) "
                "VALUES (%s, %s, %s, 1, 'mapped') RETURNING id",
                (venue_id, market.provider_market_key, event_id),
            ).fetchone()[0]
            for ordinal, outcome in enumerate(market.outcomes):
                canonical_id = conn.execute(
                    "INSERT INTO canonical_outcomes(event_id, slug, ordinal) "
                    "VALUES (%s, %s, %s) RETURNING id",
                    (event_id, outcome.name.casefold(), ordinal),
                ).fetchone()[0]
                conn.execute(
                    "INSERT INTO venue_outcome_map "
                    "(provider_market_id, provider_outcome_key, canonical_outcome_id, event_id, mapping_version) "
                    "VALUES (%s, %s, %s, %s, 1)",
                    (provider_market_id, outcome.provider_outcome_key, canonical_id, event_id),
                )
            assert (
                derive_enumerated_market(
                    conn,
                    derivation_id=did,
                    session_id=sid,
                    response_id=response_id,
                    venue_id=venue_id,
                    market=market,
                    mapping_version=1,
                    transform_version=1,
                    received_at=response.received_at,
                    processed_at=datetime.now(UTC),
                )
                == "derived"
            )

        assert conn.execute(
            "SELECT count(DISTINCT provider_market_key), count(*) FROM response_markets "
            "WHERE derivation_id=%s AND poll_response_id=%s",
            (did, response_id),
        ).fetchone() == (2, 2)
        assert conn.execute(
            "SELECT count(DISTINCT event_id), count(DISTINCT provider_market_key) "
            "FROM market_snapshots WHERE derivation_id=%s",
            (did,),
        ).fetchone() == (2, 2)
        assert (
            conn.execute(
                "SELECT count(DISTINCT provider_outcome_key) FROM outcome_quotes oq "
                "JOIN market_snapshots ms ON ms.id=oq.market_snapshot_id WHERE ms.derivation_id=%s",
                (did,),
            ).fetchone()[0]
            == 4
        )


@pytest.mark.parametrize("mismatch", [None, "snapshot", "quote"])
@pytest.mark.requires_services
def test_snapshot_and_quote_transform_versions_match_derivation(database_at, mismatch):
    url = database_at("head")
    with connect(url, autocommit=True) as conn:
        data = _mapped_snapshot(conn, second_response=True)
        if mismatch == "snapshot":
            with pytest.raises(psycopg.errors.ForeignKeyViolation) as error:
                _second_snapshot(conn, data, transform_version=2)
            assert error.value.diag.constraint_name == "fk_snapshot_derivation_transform"
            return

        snapshot_data = _second_snapshot(conn, data)
        snapshot_id = snapshot_data[7]
        for key in ("home", "away"):
            _membership(conn, snapshot_data, key, odds="2")
        if mismatch == "quote":
            with pytest.raises(psycopg.errors.ForeignKeyViolation) as error:
                conn.execute(
                    "INSERT INTO derived_quotes(market_snapshot_id,canonical_outcome_id,raw_implied,overround,implied_probability,transform_version) "
                    "VALUES(%s,%s,.5,1,.5,2)",
                    (snapshot_id, snapshot_data[6]["home"]),
                )
            assert error.value.diag.constraint_name == "fk_quote_snapshot_transform"
        else:
            _save_de_vig(conn, snapshot_id, snapshot_data[6], {"home": "2", "away": "2"})
            assert (
                conn.execute(
                    "SELECT count(*) FROM derived_quotes WHERE market_snapshot_id=%s",
                    (snapshot_id,),
                ).fetchone()[0]
                == 2
            )


@pytest.mark.parametrize("wrong_venue", [False, True])
@pytest.mark.requires_services
def test_first_seen_response_is_bound_to_venue_and_session(database_at, wrong_venue):
    url = database_at("head")
    with connect(url, autocommit=True) as conn:
        data = _mapped_snapshot(conn)
        _, response_id, venue_id, _, _, _, outcomes, _ = data
        selected_venue = _another_venue(conn) if wrong_venue else venue_id
        if wrong_venue:
            with pytest.raises(psycopg.errors.ForeignKeyViolation) as error:
                _observation(
                    conn, selected_venue, response_id, "match-winner", outcomes["home"], "H"
                )
            assert error.value.diag.constraint_name == "fk_observation_first_seen_provenance"
        else:
            observation_id = _observation(
                conn, selected_venue, response_id, "match-winner", outcomes["home"], "H"
            )
            assert conn.execute(
                "SELECT first_seen_session_id,first_seen_response_id FROM venue_observations WHERE id=%s",
                (observation_id,),
            ).fetchone() == (data[0], response_id)


def _observation(
    conn,
    venue_id,
    response_id,
    market_key,
    outcome_id,
    provider_key,
    *,
    identity=None,
    odds="1.72",
    absorb=True,
):
    identity = identity or observation_identity_v2(
        venue_id=venue_id,
        provider_market_key=market_key,
        canonical_outcome_id=outcome_id,
        provider_ts=None,
        price_format="decimal",
        decimal_odds=odds,
    )
    quote_digest = quote_digest_v2(price_format="decimal", decimal_odds=odds)
    conflict = "ON CONFLICT (identity_version, observation_identity) DO NOTHING" if absorb else ""
    inserted = conn.execute(
        "INSERT INTO venue_observations "
        "(venue_id, provider_market_key, canonical_outcome_id, provider_outcome_key, price_format, decimal_odds, "
        "quote_digest, identity_version, observation_identity, first_seen_response_id, first_seen_at) "
        "VALUES (%s, %s, %s, %s, 'decimal', %s, %s, 2, %s, %s, %s) "
        f"{conflict} RETURNING id",
        (
            venue_id,
            market_key,
            outcome_id,
            provider_key,
            odds,
            quote_digest,
            identity,
            response_id,
            rows.T1,
        ),
    ).fetchone()
    if inserted:
        return inserted[0]
    return conn.execute(
        "SELECT id FROM venue_observations WHERE identity_version = 2 AND observation_identity = %s",
        (identity,),
    ).fetchone()[0]


def _membership(conn, data, outcome_key, *, mapped_key=None, observation_venue=None, odds="1.72"):
    _, response_id, venue_id, _, event_id, market_id, outcome_ids, snapshot_id = data
    canonical_id = outcome_ids[outcome_key]
    provider_key = mapped_key or ("H" if outcome_key == "home" else "A")
    observed_venue = observation_venue or venue_id
    observation_id = _observation(
        conn, observed_venue, response_id, "match-winner", canonical_id, provider_key, odds=odds
    )
    conn.execute(
        "INSERT INTO outcome_quotes "
        "(market_snapshot_id, canonical_outcome_id, venue_observation_id, venue_id, provider_market_key, "
        "provider_market_id, provider_outcome_key, event_id) "
        "VALUES (%s, %s, %s, %s, 'match-winner', %s, %s, %s)",
        (snapshot_id, canonical_id, observation_id, venue_id, market_id, provider_key, event_id),
    )
    return observation_id


def _save_de_vig(conn, snapshot_id, outcome_ids, odds_by_key):
    raw = {key: Decimal(1) / Decimal(value) for key, value in odds_by_key.items()}
    total = sum(raw.values())
    for key, canonical_id in outcome_ids.items():
        conn.execute(
            "INSERT INTO derived_quotes "
            "(market_snapshot_id, canonical_outcome_id, raw_implied, overround, implied_probability, transform_version) "
            "VALUES (%s, %s, %s, %s, %s, 1)",
            (
                snapshot_id,
                canonical_id,
                raw[key].quantize(Decimal("0.000000000001"), rounding=ROUND_HALF_EVEN),
                total.quantize(Decimal("0.000000000001"), rounding=ROUND_HALF_EVEN),
                (raw[key] / total).quantize(Decimal("0.000000000001"), rounding=ROUND_HALF_EVEN),
            ),
        )


def _case(conn, clause):
    sid, response_id, venue_id = _captured(conn, seal=clause != 1)
    derivation_id = _derivation(conn, sid, mode="live" if clause == 1 else "batch")
    if clause >= 3:
        conn.execute(
            "INSERT INTO response_derivations "
            "(derivation_id, session_id, poll_response_id, status, processed_at) "
            "VALUES (%s, %s, %s, 'derived', %s)",
            (derivation_id, sid, response_id, rows.T1),
        )
    if clause >= 4:
        conn.execute(
            "INSERT INTO response_markets "
            "(derivation_id, poll_response_id, provider_market_key, venue_id, parser_version, "
            "enumerated_at, is_resp_derived) VALUES (%s, %s, 'market-unaccounted', %s, 1, %s, true)",
            (derivation_id, response_id, venue_id, rows.T1),
        )
    if clause == 5:
        event_id = conn.execute(
            "INSERT INTO events (slug, description, settlement_basis, created_at) "
            "VALUES ('clause-five-event', 'test', 'regulation_time', %s) RETURNING id",
            (rows.T0,),
        ).fetchone()[0]
        market_id = conn.execute(
            "INSERT INTO provider_markets "
            "(venue_id, provider_market_key, event_id, mapping_version, mapping_state) "
            "VALUES (%s, 'market-unaccounted', %s, 1, 'mapped') RETURNING id",
            (venue_id, event_id),
        ).fetchone()[0]
        conn.execute(
            "INSERT INTO market_derivations "
            "(derivation_id, poll_response_id, provider_market_id, provider_market_key, venue_id, "
            "status, processed_at, is_resp_derived) "
            "VALUES (%s, %s, %s, 'market-unaccounted', %s, 'derived', %s, true)",
            (derivation_id, response_id, market_id, venue_id, rows.T1),
        )
    return sid, response_id, venue_id, derivation_id


def test_derivation_tables_are_empty_on_upgrade_and_read_only_to_application_role(database_at):
    url = database_at(REV)
    with connect(url, autocommit=True) as conn:
        for table in (
            "session_derivations",
            "response_derivations",
            "response_markets",
            "market_derivations",
            "market_snapshots",
            "venue_observations",
            "outcome_quotes",
            "derived_quotes",
            "quote_confirmations",
        ):
            assert conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0
        sid, _, _ = _captured(conn)
        did = _derivation(conn, sid)
        conn.execute("SET ROLE edgewise_app")
        assert conn.execute("SELECT count(*) FROM session_derivations").fetchone()[0] == 1
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute(
                "INSERT INTO response_derivations "
                "(derivation_id, session_id, poll_response_id, status, exclusion_reason, processed_at) "
                "VALUES (%s, %s, 0, 'excluded', 'malformed_payload', now())",
                (did, sid),
            )


@pytest.mark.path("23", "rejection")
@pytest.mark.parametrize(
    ("clause", "message"),
    [
        (1, "completion requires sealed session"),
        (2, "completion clause 2"),
        (3, "completion clause 3"),
        (4, "completion clause 4"),
        (5, "completion clause 5"),
    ],
)
def test_completion_refuses_each_clause_independently(database_at, clause, message):
    url = database_at(REV)
    with connect(url, autocommit=True) as conn:
        _, _, _, derivation_id = _case(conn, clause)
        with pytest.raises(REFUSED, match=message):
            _complete(conn, derivation_id)


@pytest.mark.path("23", "rejection")
def test_completion_accepts_a_fresh_derivation_when_all_five_clauses_hold(database_at):
    url = database_at(REV)
    with connect(url, autocommit=True) as conn:
        sid, response_id, _ = _captured(conn)
        derivation_id = _derivation(conn, sid)
        _response_accounting(conn, derivation_id, sid, response_id, status="excluded")
        _complete(conn, derivation_id)
        assert (
            conn.execute(
                "SELECT state FROM session_derivations WHERE id = %s", (derivation_id,)
            ).fetchone()[0]
            == "complete"
        )


@pytest.mark.path("23", "race")
def test_completion_workers_settle_once(database_at):
    url = database_at(REV)
    with connect(url, autocommit=True) as conn:
        sid, response_id, _ = _captured(conn)
        did = _derivation(conn, sid)
        _response_accounting(conn, did, sid, response_id, status="excluded")
    outcomes = _race(url, lambda conn: _complete(conn, did), lambda conn: _complete(conn, did))
    assert sorted(outcomes) == ["accepted", "refused"]
    with connect(url) as conn:
        assert (
            conn.execute("SELECT state FROM session_derivations WHERE id = %s", (did,)).fetchone()[
                0
            ]
            == "complete"
        )


@pytest.mark.path("16", "race")
def test_quote_confirmation_race_cannot_write_after_freeze(database_at):
    url = database_at(REV)
    with connect(url, autocommit=True) as conn:
        data = _mapped_snapshot(conn)
        sid, response_id, _, did, _, _, outcomes, snapshot_id = data

    def add_confirmation(conn):
        conn.execute(
            "INSERT INTO quote_confirmations "
            "(derivation_id, session_id, market_snapshot_id, canonical_outcome_id, poll_response_id, confirmed_at, value_changed) "
            "VALUES (%s, %s, %s, %s, %s, %s, false)",
            (did, sid, snapshot_id, outcomes["home"], response_id, rows.T2),
        )

    _race(url, add_confirmation, lambda conn: _complete(conn, did))
    with connect(url) as conn:
        assert (
            conn.execute("SELECT state FROM session_derivations WHERE id = %s", (did,)).fetchone()[
                0
            ]
            == "complete"
        )
        assert (
            conn.execute(
                "SELECT count(*) FROM quote_confirmations WHERE derivation_id = %s", (did,)
            ).fetchone()[0]
            <= 1
        )


@pytest.mark.path("18", "race")
def test_outcome_membership_race_cannot_write_after_freeze(database_at):
    url = database_at(REV)
    with connect(url, autocommit=True) as conn:
        data = _mapped_snapshot(conn)
        _membership(conn, data, "home")
        _, response_id, venue_id, did, event_id, market_id, outcomes, snapshot_id = data
        observation_id = _observation(
            conn, venue_id, response_id, "match-winner", outcomes["away"], "A", odds="2.30"
        )

    def add_membership(conn):
        conn.execute(
            "INSERT INTO outcome_quotes "
            "(market_snapshot_id, canonical_outcome_id, venue_observation_id, venue_id, provider_market_key, provider_market_id, provider_outcome_key, event_id) "
            "VALUES (%s, %s, %s, %s, 'match-winner', %s, 'A', %s)",
            (snapshot_id, outcomes["away"], observation_id, venue_id, market_id, event_id),
        )

    _race(url, add_membership, lambda conn: _complete(conn, did))
    with connect(url) as conn:
        assert (
            conn.execute("SELECT state FROM session_derivations WHERE id = %s", (did,)).fetchone()[
                0
            ]
            == "complete"
        )
        assert conn.execute(
            "SELECT count(*) FROM outcome_quotes WHERE market_snapshot_id = %s", (snapshot_id,)
        ).fetchone()[0] in (1, 2)


@pytest.mark.path("17", "race")
def test_snapshot_racing_completion_is_durable_or_completion_is_refused(database_at):
    url = database_at(REV)
    with connect(url, autocommit=True) as conn:
        data = _mapped_snapshot(conn, second_response=True)
        sid, _, venue_id, did, event_id, _, _, _ = data
        response_id = conn.execute(
            "SELECT id FROM poll_responses WHERE session_id = %s ORDER BY id DESC LIMIT 1",
            (sid,),
        ).fetchone()[0]
        _response_accounting(conn, did, sid, response_id, status="derived")
        conn.execute(
            "INSERT INTO response_markets "
            "(derivation_id, poll_response_id, provider_market_key, venue_id, parser_version, enumerated_at, is_resp_derived) "
            "VALUES (%s, %s, 'race-market', %s, 1, %s, true)",
            (did, response_id, venue_id, rows.T2),
        )
        market_id = conn.execute(
            "INSERT INTO provider_markets "
            "(venue_id, provider_market_key, event_id, mapping_version, mapping_state) "
            "VALUES (%s, 'race-market', %s, 1, 'mapped') RETURNING id",
            (venue_id, event_id),
        ).fetchone()[0]
        conn.execute(
            "INSERT INTO market_derivations "
            "(derivation_id, poll_response_id, provider_market_id, provider_market_key, venue_id, status, processed_at, is_resp_derived) "
            "VALUES (%s, %s, %s, 'race-market', %s, 'derived', %s, true)",
            (did, response_id, market_id, venue_id, rows.T2),
        )

    def add_snapshot(conn):
        conn.execute(
            "INSERT INTO market_snapshots "
            "(derivation_id, session_id, poll_response_id, provider_market_id, venue_id, provider_market_key, event_id, "
            "mapping_version, transform_version, is_derived, received_ts, ordering_basis, outcome_set_state) "
            "VALUES (%s, %s, %s, %s, %s, 'race-market', %s, 1, 1, true, %s, 'received_ts', 'complete')",
            (did, sid, response_id, market_id, venue_id, event_id, rows.T2),
        )

    outcomes = _race(url, add_snapshot, lambda conn: _complete(conn, did))
    with connect(url) as conn:
        state, snapshot_count = conn.execute(
            "SELECT d.state, count(s.id) FROM session_derivations d "
            "LEFT JOIN market_snapshots s ON s.derivation_id = d.id AND s.poll_response_id = %s "
            "WHERE d.id = %s GROUP BY d.state",
            (response_id, did),
        ).fetchone()
        if outcomes == ("accepted", "refused"):
            assert (state, snapshot_count) == ("building", 1)
        else:
            assert outcomes == ("refused", "accepted")
            assert (state, snapshot_count) == ("complete", 0)


@pytest.mark.path("24", "rejection")
def test_terminal_derivation_cannot_be_rewritten_or_deleted(database_at):
    url = database_at(REV)
    with connect(url, autocommit=True) as conn:
        sid, response_id, _ = _captured(conn)
        derivation_id = _derivation(conn, sid)
        _response_accounting(conn, derivation_id, sid, response_id)
        _complete(conn, derivation_id)
        with pytest.raises(
            psycopg.errors.ObjectNotInPrerequisiteState, match="terminal and immutable"
        ):
            conn.execute(
                "UPDATE session_derivations SET derivation_version = 2 WHERE id = %s",
                (derivation_id,),
            )
        with pytest.raises(psycopg.errors.RestrictViolation, match="immutable"):
            conn.execute("DELETE FROM session_derivations WHERE id = %s", (derivation_id,))


@pytest.mark.path("17", "rejection")
def test_market_snapshot_insert_is_refused_after_derivation_completion(database_at):
    url = database_at(REV)
    with connect(url, autocommit=True) as conn:
        sid, response_id, _ = _captured(conn)
        did = _derivation(conn, sid)
        _response_accounting(conn, did, sid, response_id)
        _complete(conn, did)
        with pytest.raises(psycopg.errors.ObjectNotInPrerequisiteState, match="not building"):
            conn.execute(
                "INSERT INTO market_snapshots "
                "(derivation_id, session_id, poll_response_id, provider_market_id, venue_id, provider_market_key, "
                "event_id, mapping_version, transform_version, is_derived, received_ts, ordering_basis, outcome_set_state) "
                "VALUES (%s, %s, %s, 0, 0, 'x', 0, 1, 1, true, %s, 'received_ts', 'complete')",
                (did, sid, response_id, rows.T1),
            )


@pytest.mark.path("16", "rejection")
def test_quote_confirmation_insert_is_refused_after_derivation_completion(database_at):
    url = database_at(REV)
    with connect(url, autocommit=True) as conn:
        sid, response_id, _ = _captured(conn)
        did = _derivation(conn, sid)
        _response_accounting(conn, did, sid, response_id)
        _complete(conn, did)
        with pytest.raises(psycopg.errors.ObjectNotInPrerequisiteState, match="not building"):
            conn.execute(
                "INSERT INTO quote_confirmations "
                "(derivation_id, session_id, market_snapshot_id, canonical_outcome_id, poll_response_id, confirmed_at, value_changed) "
                "VALUES (%s, %s, 0, 0, %s, %s, false)",
                (did, sid, response_id, rows.T1),
            )


@pytest.mark.path("18", "rejection")
def test_membership_and_derived_quote_inserts_are_refused_after_completion(database_at):
    url = database_at(REV)
    with connect(url, autocommit=True) as conn:
        data = _mapped_snapshot(conn)
        _, response_id, venue_id, did, event_id, market_id, outcome_ids, snapshot_id = data
        observation_id = _observation(
            conn, venue_id, response_id, "match-winner", outcome_ids["home"], "H"
        )
        _complete(conn, did)
        with pytest.raises(psycopg.errors.ObjectNotInPrerequisiteState, match="not building"):
            conn.execute(
                "INSERT INTO outcome_quotes "
                "(market_snapshot_id, canonical_outcome_id, venue_observation_id, venue_id, provider_market_key, "
                "provider_market_id, provider_outcome_key, event_id) VALUES (%s, %s, %s, %s, 'match-winner', %s, 'H', %s)",
                (snapshot_id, outcome_ids["home"], observation_id, venue_id, market_id, event_id),
            )
        with pytest.raises(psycopg.errors.ObjectNotInPrerequisiteState, match="not building"):
            conn.execute(
                "INSERT INTO derived_quotes "
                "(market_snapshot_id, canonical_outcome_id, raw_implied, overround, implied_probability, transform_version) "
                "VALUES (%s, %s, 0.5, 1, 0.5, 1)",
                (snapshot_id, outcome_ids["home"]),
            )


@pytest.mark.path("19", "rejection")
def test_response_accounting_is_append_only(database_at):
    url = database_at(REV)
    with connect(url, autocommit=True) as conn:
        sid, response_id, _ = _captured(conn)
        did = _derivation(conn, sid)
        _response_accounting(conn, did, sid, response_id)
        with pytest.raises(psycopg.errors.RestrictViolation, match="immutable"):
            conn.execute("UPDATE response_derivations SET processed_at = %s", (rows.T2,))
        with pytest.raises(psycopg.errors.RestrictViolation, match="immutable"):
            conn.execute("DELETE FROM response_derivations")


@pytest.mark.path("27", "rejection")
def test_shared_observation_identity_is_unique_and_new_identity_is_accepted(database_at):
    url = database_at(REV)
    with connect(url, autocommit=True) as conn:
        data = _mapped_snapshot(conn)
        _, response_id, venue_id, _, _, _, outcomes, _ = data
        digest = rows.sha(b"same-observation-identity")
        _observation(
            conn, venue_id, response_id, "match-winner", outcomes["home"], "H", identity=digest
        )
        with pytest.raises(psycopg.errors.UniqueViolation) as duplicate:
            _observation(
                conn,
                venue_id,
                response_id,
                "match-winner",
                outcomes["home"],
                "H",
                identity=digest,
                absorb=False,
            )
        assert (
            duplicate.value.diag.constraint_name
            == "venue_observations_identity_version_observation_identity_key"
        )
        accepted = _observation(
            conn,
            venue_id,
            response_id,
            "match-winner",
            outcomes["home"],
            "H",
            identity=rows.sha(b"different-identity"),
        )
        assert accepted


@pytest.mark.path("48", "rejection")
def test_price_less_observation_is_refused_and_usable_price_is_accepted(database_at):
    url = database_at(REV)
    with connect(url, autocommit=True) as conn:
        data = _mapped_snapshot(conn)
        _, response_id, venue_id, _, _, _, outcome_ids, _ = data
        accepted = _observation(
            conn, venue_id, response_id, "match-winner", outcome_ids["home"], "H"
        )
        assert accepted
        with pytest.raises(psycopg.errors.CheckViolation) as malformed:
            conn.execute(
                "INSERT INTO venue_observations "
                "(venue_id, provider_market_key, canonical_outcome_id, provider_outcome_key, price_format, "
                "quote_digest, identity_version, observation_identity, first_seen_response_id, first_seen_at) "
                "VALUES (%s, 'match-winner', %s, 'H', 'decimal', %s, 2, %s, %s, %s)",
                (
                    venue_id,
                    outcome_ids["home"],
                    rows.sha(b"empty-price"),
                    rows.sha(b"malformed-observation"),
                    response_id,
                    rows.T1,
                ),
            )
        assert malformed.value.diag.constraint_name == "venue_observations_usable_price"


@pytest.mark.path("48", "rejection")
def test_price_outside_declared_format_is_refused(database_at):
    url = database_at(REV)
    with connect(url, autocommit=True) as conn:
        data = _mapped_snapshot(conn)
        _, response_id, venue_id, _, _, _, outcome_ids, _ = data
        accepted = _observation(
            conn, venue_id, response_id, "match-winner", outcome_ids["home"], "H"
        )
        assert accepted
        with pytest.raises(psycopg.errors.CheckViolation) as invalid_format:
            conn.execute(
                "INSERT INTO venue_observations "
                "(venue_id, provider_market_key, canonical_outcome_id, provider_outcome_key, price_format, "
                "last, quote_digest, identity_version, observation_identity, first_seen_response_id, first_seen_at) "
                "VALUES (%s, 'match-winner', %s, 'H', 'decimal', 0.62, %s, 2, %s, %s, %s)",
                (
                    venue_id,
                    outcome_ids["home"],
                    rows.sha(b"wrong-format"),
                    rows.sha(b"wrong-format-observation"),
                    response_id,
                    rows.T1,
                ),
            )
        assert invalid_format.value.diag.constraint_name == "venue_observations_usable_price"


@pytest.mark.path("49", "rejection")
def test_wave_2_observation_refuses_legacy_identity_version(database_at):
    url = database_at(REV)
    with connect(url, autocommit=True) as conn:
        data = _mapped_snapshot(conn)
        _, response_id, venue_id, _, _, _, outcome_ids, _ = data
        with pytest.raises(psycopg.errors.CheckViolation) as legacy:
            conn.execute(
                "INSERT INTO venue_observations "
                "(venue_id, provider_market_key, canonical_outcome_id, provider_outcome_key, price_format, "
                "decimal_odds, quote_digest, identity_version, observation_identity, first_seen_response_id, first_seen_at) "
                "VALUES (%s, 'match-winner', %s, 'H', 'decimal', 1.72, %s, 1, %s, %s, %s)",
                (
                    venue_id,
                    outcome_ids["home"],
                    rows.sha(b"legacy-version"),
                    rows.sha(b"legacy-observation"),
                    response_id,
                    rows.T1,
                ),
            )
        assert legacy.value.diag.constraint_name == "venue_observations_identity_version_check"
        accepted = _observation(
            conn, venue_id, response_id, "match-winner", outcome_ids["home"], "H"
        )
        assert accepted


@pytest.mark.path("49", "rejection")
def test_derivation_identity_version_defaults_to_v2_and_rejects_legacy(database_at):
    url = database_at(REV)
    with connect(url, autocommit=True) as conn:
        sid, _, _ = _captured(conn)
        accepted = _derivation(conn, sid)
        version = conn.execute(
            "SELECT identity_version FROM session_derivations WHERE id = %s", (accepted,)
        ).fetchone()[0]
        assert version == 2
        with pytest.raises(psycopg.errors.CheckViolation) as legacy:
            _derivation(conn, sid, version=2, identity_version=1)
        assert legacy.value.diag.constraint_name == "session_derivations_identity_version_check"


@pytest.mark.path("50", "rejection")
def test_market_enumeration_is_closed_after_accounting_starts(database_at):
    url = database_at(REV)
    with connect(url, autocommit=True) as conn:
        data = _mapped_snapshot(conn)
        _, response_id, venue_id, derivation_id, _, _, _, _ = data
        assert (
            conn.execute(
                "SELECT count(*) FROM response_markets "
                "WHERE derivation_id = %s AND poll_response_id = %s",
                (derivation_id, response_id),
            ).fetchone()[0]
            == 1
        )
        assert (
            conn.execute(
                "SELECT count(*) FROM market_derivations "
                "WHERE derivation_id = %s AND poll_response_id = %s",
                (derivation_id, response_id),
            ).fetchone()[0]
            == 1
        )
        with pytest.raises(
            psycopg.errors.CheckViolation,
            match="market enumeration cannot be extended after market accounting begins",
        ):
            conn.execute(
                "INSERT INTO response_markets "
                "(derivation_id, poll_response_id, provider_market_key, venue_id, parser_version, enumerated_at, is_resp_derived) "
                "VALUES (%s, %s, 'late-market', %s, 1, %s, true)",
                (derivation_id, response_id, venue_id, rows.T1),
            )


@pytest.mark.path("50", "rejection")
def test_retained_multimarket_parse_is_committed_before_accounting(database_at):
    url = database_at(REV)
    fixture = Path(__file__).parents[2] / "fixtures" / "wave2" / "synthetic_alpha_bulk_quotes.json"
    body = fixture.read_bytes()
    adapter = SyntheticAlphaAdapter()
    request = next(
        item
        for item in adapter.request_plan(AdapterContext("football", "cup"))
        if item.kind == "bulk_quotes"
    )
    now = datetime(2026, 10, 10, 9, tzinfo=UTC)
    with connect(url, autocommit=True) as conn:
        sid, response_id, venue_id = _captured(conn, body=body)
        did = _derivation(conn, sid)
        response = RawResponse(200, now, request.url, {"Content-Type": "application/json"}, body)
        parsed = parse_retained_response(adapter, request, response)
        keys = record_response_enumeration(
            conn,
            derivation_id=did,
            session_id=sid,
            response_id=response_id,
            venue_id=venue_id,
            parser_version=1,
            parsed=parsed,
            processed_at=now,
        )
        assert len(keys) == 2
        rows_written = conn.execute(
            "SELECT provider_market_key FROM response_markets "
            "WHERE derivation_id = %s AND poll_response_id = %s ORDER BY provider_market_key",
            (did, response_id),
        ).fetchall()
        assert tuple(row[0] for row in rows_written) == tuple(sorted(keys))
        with (
            pytest.raises(RuntimeError, match="commit before market accounting"),
            conn.transaction(),
        ):
            record_response_enumeration(
                conn,
                derivation_id=did,
                session_id=sid,
                response_id=response_id,
                venue_id=venue_id,
                parser_version=1,
                parsed=parsed,
                processed_at=now,
            )


@pytest.mark.req("DATA-01", "VAL-01", "VAL-04", level="foundation")
def test_mapped_market_derivation_persists_stable_observations_and_de_vig(database_at):
    url = database_at(REV)
    now = datetime(2026, 10, 10, 9, tzinfo=UTC)
    parsed_market = ParsedMarket(
        "synthetic-event",
        "match-winner",
        "Match winner",
        (
            ParsedOutcome("home", "Home", "1.72"),
            ParsedOutcome("away", "Away", "2.30"),
        ),
        datetime(2026, 10, 10, 8, tzinfo=UTC),
    )
    with connect(url, autocommit=True) as conn:
        sid, response_id, venue_id = _captured(conn, body=b"retained synthetic fixture bytes")
        did = _derivation(conn, sid)
        parsed = ParsedResponse("derived", None, (parsed_market,))
        assert record_response_enumeration(
            conn,
            derivation_id=did,
            session_id=sid,
            response_id=response_id,
            venue_id=venue_id,
            parser_version=1,
            parsed=parsed,
            processed_at=now,
        ) == ("match-winner",)
        event_id = conn.execute(
            "INSERT INTO events (slug, description, settlement_basis, created_at) "
            "VALUES ('derived-worker-event', 'synthetic worker event', 'regulation_time', %s) RETURNING id",
            (rows.T0,),
        ).fetchone()[0]
        outcomes = {}
        for ordinal, slug in enumerate(("home", "away")):
            outcomes[slug] = conn.execute(
                "INSERT INTO canonical_outcomes (event_id, slug, ordinal) VALUES (%s, %s, %s) RETURNING id",
                (event_id, slug, ordinal),
            ).fetchone()[0]
        market_id = conn.execute(
            "INSERT INTO provider_markets (venue_id, provider_market_key, event_id, mapping_version, mapping_state) "
            "VALUES (%s, 'match-winner', %s, 1, 'mapped') RETURNING id",
            (venue_id, event_id),
        ).fetchone()[0]
        for provider_key, slug in (("home", "home"), ("away", "away")):
            conn.execute(
                "INSERT INTO venue_outcome_map "
                "(provider_market_id, provider_outcome_key, canonical_outcome_id, event_id, mapping_version) "
                "VALUES (%s, %s, %s, %s, 1)",
                (market_id, provider_key, outcomes[slug], event_id),
            )
        assert (
            derive_enumerated_market(
                conn,
                derivation_id=did,
                session_id=sid,
                response_id=response_id,
                venue_id=venue_id,
                market=parsed_market,
                mapping_version=1,
                transform_version=1,
                received_at=now,
                processed_at=now,
            )
            == "derived"
        )
        snapshot_id = conn.execute(
            "SELECT id FROM market_snapshots WHERE derivation_id = %s", (did,)
        ).fetchone()[0]
        rows_written = conn.execute(
            "SELECT co.slug, dq.implied_probability, vo.identity_version, vo.provider_ts "
            "FROM derived_quotes dq JOIN outcome_quotes oq USING (market_snapshot_id, canonical_outcome_id) "
            "JOIN canonical_outcomes co ON co.id = oq.canonical_outcome_id "
            "JOIN venue_observations vo ON vo.id = oq.venue_observation_id "
            "WHERE dq.market_snapshot_id = %s ORDER BY co.slug",
            (snapshot_id,),
        ).fetchall()
        assert rows_written == [
            ("away", Decimal("0.427860696517"), 2, parsed_market.provider_ts),
            ("home", Decimal("0.572139303483"), 2, parsed_market.provider_ts),
        ]
        assert conn.execute(
            "SELECT provider_ts, ordering_basis FROM market_snapshots WHERE id = %s",
            (snapshot_id,),
        ).fetchone() == (parsed_market.provider_ts, "provider_ts")
        assert (
            conn.execute(
                "SELECT count(*) FROM quote_confirmations WHERE market_snapshot_id = %s",
                (snapshot_id,),
            ).fetchone()[0]
            == 2
        )
        _complete(conn, did)


@pytest.mark.path("28", "rejection")
def test_incomplete_outcome_set_cannot_be_de_vigged(database_at):
    url = database_at(REV)
    with connect(url, autocommit=True) as conn:
        data = _mapped_snapshot(conn)
        _, _, _, _, _, _, outcomes, snapshot_id = data
        # A valid first membership is insufficient: the second canonical outcome is absent.
        _membership(conn, data, "home")
        with pytest.raises(psycopg.errors.CheckViolation, match="covers 1/2 canonical outcomes"):
            conn.execute(
                "INSERT INTO derived_quotes "
                "(market_snapshot_id, canonical_outcome_id, raw_implied, overround, implied_probability, transform_version) "
                "VALUES (%s, %s, 0.581395348837, 1.016177957533, 0.572139303482, 1)",
                (snapshot_id, outcomes["home"]),
            )


def test_complete_outcome_set_is_accepted_and_normalised(database_at):
    url = database_at(REV)
    with connect(url, autocommit=True) as conn:
        data = _mapped_snapshot(conn)
        _, response_id, _, _, _, _, outcomes, snapshot_id = data
        _membership(conn, data, "home", odds="1.72")
        _membership(conn, data, "away", odds="2.30")
        _save_de_vig(conn, snapshot_id, outcomes, {"home": "1.72", "away": "2.30"})
        values = dict(
            conn.execute(
                "SELECT co.slug, dq.implied_probability FROM derived_quotes dq "
                "JOIN canonical_outcomes co ON co.id = dq.canonical_outcome_id "
                "WHERE dq.market_snapshot_id = %s",
                (snapshot_id,),
            ).fetchall()
        )
        assert values["home"] == Decimal("0.572139303483")
        assert values["away"] == Decimal("0.427860696517")
        confirmation_id = conn.execute(
            "INSERT INTO quote_confirmations "
            "(derivation_id, session_id, market_snapshot_id, canonical_outcome_id, poll_response_id, confirmed_at, value_changed) "
            "VALUES (%s, %s, %s, %s, %s, %s, false) RETURNING id",
            (data[3], data[0], snapshot_id, outcomes["home"], response_id, rows.T2),
        ).fetchone()[0]
        assert confirmation_id


@pytest.mark.req("DATA-01", "VAL-04", level="foundation")
def test_shared_raw_observation_is_stable_across_mapping_versions_and_derivations(database_at):
    url = database_at(REV)
    with connect(url, autocommit=True) as conn:
        first = _mapped_snapshot(conn)
        sid, response_id, venue_id, first_did, event_id, _, outcomes, first_snapshot = first
        first_home = _membership(conn, first, "home", odds="1.72")
        _membership(conn, first, "away", odds="2.30")
        _save_de_vig(conn, first_snapshot, outcomes, {"home": "1.72", "away": "2.30"})
        second_did = _derivation(conn, sid, version=2, mapping_version=2)
        conn.execute(
            "INSERT INTO response_derivations "
            "(derivation_id, session_id, poll_response_id, status, processed_at) "
            "VALUES (%s, %s, %s, 'derived', %s)",
            (second_did, sid, response_id, rows.T1),
        )
        second_market = conn.execute(
            "INSERT INTO provider_markets (venue_id, provider_market_key, event_id, mapping_version, mapping_state) "
            "VALUES (%s, 'match-winner', %s, 2, 'mapped') RETURNING id",
            (venue_id, event_id),
        ).fetchone()[0]
        for provider_key, outcome_key in (("H", "home"), ("A", "away")):
            conn.execute(
                "INSERT INTO venue_outcome_map "
                "(provider_market_id, provider_outcome_key, canonical_outcome_id, event_id, mapping_version) "
                "VALUES (%s, %s, %s, %s, 2)",
                (second_market, provider_key, outcomes[outcome_key], event_id),
            )
        conn.execute(
            "INSERT INTO response_markets "
            "(derivation_id, poll_response_id, provider_market_key, venue_id, parser_version, enumerated_at, is_resp_derived) "
            "VALUES (%s, %s, 'match-winner', %s, 2, %s, true)",
            (second_did, response_id, venue_id, rows.T2),
        )
        conn.execute(
            "INSERT INTO market_derivations "
            "(derivation_id, poll_response_id, provider_market_id, provider_market_key, venue_id, status, processed_at, is_resp_derived) "
            "VALUES (%s, %s, %s, 'match-winner', %s, 'derived', %s, true)",
            (second_did, response_id, second_market, venue_id, rows.T2),
        )
        second_snapshot = conn.execute(
            "INSERT INTO market_snapshots "
            "(derivation_id, session_id, poll_response_id, provider_market_id, venue_id, provider_market_key, "
            "event_id, mapping_version, transform_version, is_derived, received_ts, ordering_basis, outcome_set_state) "
            "VALUES (%s, %s, %s, %s, %s, 'match-winner', %s, 2, 1, true, %s, 'received_ts', 'complete') RETURNING id",
            (second_did, sid, response_id, second_market, venue_id, event_id, rows.T2),
        ).fetchone()[0]
        second_data = (
            sid,
            response_id,
            venue_id,
            second_did,
            event_id,
            second_market,
            outcomes,
            second_snapshot,
        )
        second_home = _membership(conn, second_data, "home", odds="1.72")
        _membership(conn, second_data, "away", odds="2.10")
        _save_de_vig(conn, second_snapshot, outcomes, {"home": "1.72", "away": "2.10"})
        assert first_home == second_home
        probabilities = conn.execute(
            "SELECT market_snapshot_id, implied_probability FROM derived_quotes "
            "WHERE canonical_outcome_id = %s ORDER BY market_snapshot_id",
            (outcomes["home"],),
        ).fetchall()
        assert len(probabilities) == 2
        assert probabilities[0][1] == Decimal("0.572139303483")
        assert probabilities[1][1] == Decimal("0.549738219895")
        assert first_did != second_did


@pytest.mark.path("44", "rejection")
def test_market_accounting_requires_a_parser_enumeration(database_at):
    url = database_at(REV)
    with connect(url, autocommit=True) as conn:
        sid, response_id, venue_id = _captured(conn)
        did = _derivation(conn, sid)
        conn.execute(
            "INSERT INTO response_derivations "
            "(derivation_id, session_id, poll_response_id, status, processed_at) "
            "VALUES (%s, %s, %s, 'derived', %s)",
            (did, sid, response_id, rows.T1),
        )
        event_id = conn.execute(
            "INSERT INTO events (slug, description, settlement_basis, created_at) "
            "VALUES ('enumeration-required', 'test', 'regulation_time', %s) RETURNING id",
            (rows.T0,),
        ).fetchone()[0]
        market_id = conn.execute(
            "INSERT INTO provider_markets (venue_id, provider_market_key, event_id, mapping_version, mapping_state) "
            "VALUES (%s, 'un-enumerated', %s, 1, 'mapped') RETURNING id",
            (venue_id, event_id),
        ).fetchone()[0]
        with pytest.raises(psycopg.errors.ForeignKeyViolation) as missing:
            conn.execute(
                "INSERT INTO market_derivations "
                "(derivation_id, poll_response_id, provider_market_id, provider_market_key, venue_id, status, exclusion_reason, processed_at, is_resp_derived) "
                "VALUES (%s, %s, %s, 'un-enumerated', %s, 'excluded', 'unmapped_market', %s, true)",
                (did, response_id, market_id, venue_id, rows.T1),
            )
        assert missing.value.diag.constraint_name == "fk_market_derivations_enumerated_market"


@pytest.mark.path("32", "rejection")
def test_response_derivation_cannot_cross_session_and_valid_session_pair_is_accepted(database_at):
    url = database_at(REV)
    with connect(url, autocommit=True) as conn:
        sid_a, _, _ = _captured(conn)
        sid_b, response_b, _ = _captured(conn)
        derivation_a = _derivation(conn, sid_a)
        with pytest.raises(psycopg.errors.ForeignKeyViolation) as mismatch:
            _response_accounting(conn, derivation_a, sid_b, response_b)
        assert (
            mismatch.value.diag.constraint_name
            == "response_derivations_derivation_id_session_id_fkey"
        )
        derivation_b = _derivation(conn, sid_b)
        _response_accounting(conn, derivation_b, sid_b, response_b)
        assert (
            conn.execute(
                "SELECT count(*) FROM response_derivations WHERE derivation_id = %s",
                (derivation_b,),
            ).fetchone()[0]
            == 1
        )


@pytest.mark.path("26", "rejection")
def test_derived_quote_requires_a_membership_and_valid_memberships_are_accepted(database_at):
    url = database_at(REV)
    with connect(url, autocommit=True) as conn:
        data = _mapped_snapshot(conn)
        _, _, _, _, _, _, outcomes, snapshot_id = data
        _membership(conn, data, "home")
        _membership(conn, data, "away", odds="2.30")
        with pytest.raises(psycopg.errors.ForeignKeyViolation) as missing:
            conn.execute(
                "INSERT INTO derived_quotes "
                "(market_snapshot_id, canonical_outcome_id, raw_implied, overround, implied_probability, transform_version) "
                "VALUES (%s, 999999999, 0.5, 1, 0.5, 1)",
                (snapshot_id,),
            )
        assert (
            missing.value.diag.constraint_name
            == "derived_quotes_market_snapshot_id_canonical_outcome_id_fkey"
        )
        _save_de_vig(conn, snapshot_id, outcomes, {"home": "1.72", "away": "2.30"})
        assert (
            conn.execute(
                "SELECT count(*) FROM derived_quotes WHERE market_snapshot_id = %s", (snapshot_id,)
            ).fetchone()[0]
            == 2
        )


@pytest.mark.path("33", "rejection")
def test_snapshot_cannot_be_created_under_excluded_market_accounting(database_at):
    url = database_at(REV)
    with connect(url, autocommit=True) as conn:
        sid, response_id, venue_id = _captured(conn)
        did = _derivation(conn, sid)
        conn.execute(
            "INSERT INTO response_derivations "
            "(derivation_id, session_id, poll_response_id, status, processed_at) "
            "VALUES (%s, %s, %s, 'derived', %s)",
            (did, sid, response_id, rows.T1),
        )
        event_id = conn.execute(
            "INSERT INTO events (slug, description, settlement_basis, created_at) "
            "VALUES ('excluded-market-event', 'test', 'regulation_time', %s) RETURNING id",
            (rows.T0,),
        ).fetchone()[0]
        market_id = conn.execute(
            "INSERT INTO provider_markets (venue_id, provider_market_key, event_id, mapping_version, mapping_state) "
            "VALUES (%s, 'excluded-market', %s, 1, 'mapped') RETURNING id",
            (venue_id, event_id),
        ).fetchone()[0]
        conn.execute(
            "INSERT INTO response_markets "
            "(derivation_id, poll_response_id, provider_market_key, venue_id, parser_version, enumerated_at, is_resp_derived) "
            "VALUES (%s, %s, 'excluded-market', %s, 1, %s, true)",
            (did, response_id, venue_id, rows.T1),
        )
        conn.execute(
            "INSERT INTO market_derivations "
            "(derivation_id, poll_response_id, provider_market_id, provider_market_key, venue_id, status, exclusion_reason, processed_at, is_resp_derived) "
            "VALUES (%s, %s, %s, 'excluded-market', %s, 'excluded', 'unmapped_market', %s, true)",
            (did, response_id, market_id, venue_id, rows.T1),
        )
        with pytest.raises(psycopg.errors.ForeignKeyViolation) as excluded:
            conn.execute(
                "INSERT INTO market_snapshots "
                "(derivation_id, session_id, poll_response_id, provider_market_id, venue_id, provider_market_key, "
                "event_id, mapping_version, transform_version, is_derived, received_ts, ordering_basis, outcome_set_state) "
                "VALUES (%s, %s, %s, %s, %s, 'excluded-market', %s, 1, 1, true, %s, 'received_ts', 'complete')",
                (did, sid, response_id, market_id, venue_id, event_id, rows.T1),
            )
        assert excluded.value.diag.constraint_name == "fk_market_snapshots_derived_market"


@pytest.mark.path("35", "rejection")
def test_outcome_membership_requires_snapshot_and_observation_venue_market_agreement(database_at):
    url = database_at(REV)
    with connect(url, autocommit=True) as conn:
        data = _mapped_snapshot(conn)
        outcomes = data[6]
        other_venue = _another_venue(conn)
        with pytest.raises(psycopg.errors.ForeignKeyViolation):
            _membership(conn, data, "home", observation_venue=other_venue)
        accepted = _membership(conn, data, "home")
        assert accepted
        assert outcomes["home"]


@pytest.mark.path("37", "rejection")
def test_market_accounting_requires_response_and_market_venue_agreement(database_at):
    url = database_at(REV)
    with connect(url, autocommit=True) as conn:
        sid, response_id, venue_id = _captured(conn)
        did = _derivation(conn, sid)
        conn.execute(
            "INSERT INTO response_derivations "
            "(derivation_id, session_id, poll_response_id, status, processed_at) "
            "VALUES (%s, %s, %s, 'derived', %s)",
            (did, sid, response_id, rows.T1),
        )
        other_venue = _another_venue(conn)
        event_id = conn.execute(
            "INSERT INTO events (slug, description, settlement_basis, created_at) "
            "VALUES ('venue-mismatch-event', 'test', 'regulation_time', %s) RETURNING id",
            (rows.T0,),
        ).fetchone()[0]
        market_id = conn.execute(
            "INSERT INTO provider_markets (venue_id, provider_market_key, event_id, mapping_version, mapping_state) "
            "VALUES (%s, 'venue-mismatch-market', %s, 1, 'mapped') RETURNING id",
            (other_venue, event_id),
        ).fetchone()[0]
        conn.execute(
            "INSERT INTO response_markets "
            "(derivation_id, poll_response_id, provider_market_key, venue_id, parser_version, enumerated_at, is_resp_derived) "
            "VALUES (%s, %s, 'venue-mismatch-market', %s, 1, %s, true)",
            (did, response_id, venue_id, rows.T1),
        )
        with pytest.raises(psycopg.errors.ForeignKeyViolation) as mismatch:
            conn.execute(
                "INSERT INTO market_derivations "
                "(derivation_id, poll_response_id, provider_market_id, provider_market_key, venue_id, status, processed_at, is_resp_derived) "
                "VALUES (%s, %s, %s, 'venue-mismatch-market', %s, 'derived', %s, true)",
                (did, response_id, market_id, other_venue, rows.T1),
            )
        assert (
            mismatch.value.diag.constraint_name
            == "market_derivations_poll_response_id_venue_id_fkey"
        )
        accepted = _mapped_snapshot(conn)
        assert accepted[5]


@pytest.mark.path("38", "rejection")
def test_market_accounting_cannot_belong_to_an_excluded_response(database_at):
    url = database_at(REV)
    with connect(url, autocommit=True) as conn:
        sid, response_id, venue_id = _captured(conn)
        did = _derivation(conn, sid)
        conn.execute(
            "INSERT INTO response_derivations "
            "(derivation_id, session_id, poll_response_id, status, exclusion_reason, processed_at) "
            "VALUES (%s, %s, %s, 'excluded', 'malformed_payload', %s)",
            (did, sid, response_id, rows.T1),
        )
        event_id = conn.execute(
            "INSERT INTO events (slug, description, settlement_basis, created_at) "
            "VALUES ('excluded-response-event', 'test', 'regulation_time', %s) RETURNING id",
            (rows.T0,),
        ).fetchone()[0]
        market_id = conn.execute(
            "INSERT INTO provider_markets (venue_id, provider_market_key, event_id, mapping_version, mapping_state) "
            "VALUES (%s, 'excluded-response-market', %s, 1, 'mapped') RETURNING id",
            (venue_id, event_id),
        ).fetchone()[0]
        with pytest.raises(psycopg.errors.ForeignKeyViolation) as excluded:
            conn.execute(
                "INSERT INTO market_derivations "
                "(derivation_id, poll_response_id, provider_market_id, provider_market_key, venue_id, status, processed_at, is_resp_derived) "
                "VALUES (%s, %s, %s, 'excluded-response-market', %s, 'derived', %s, true)",
                (did, response_id, market_id, venue_id, rows.T1),
            )
        assert excluded.value.diag.constraint_name == "fk_market_derivations_response_is_derived"
        accepted = _mapped_snapshot(conn)
        assert accepted[5]


@pytest.mark.path("40", "rejection")
def test_market_snapshot_venue_must_match_response_venue(database_at):
    url = database_at(REV)
    with connect(url, autocommit=True) as conn:
        data = _mapped_snapshot(conn, second_response=True)
        sid, _, venue_id, did, event_id, _, _, _ = data
        response_id = conn.execute(
            "SELECT id FROM poll_responses WHERE session_id = %s ORDER BY id DESC LIMIT 1",
            (sid,),
        ).fetchone()[0]
        other_venue = _another_venue(conn)
        _response_accounting(conn, did, sid, response_id, status="derived")
        other_market = conn.execute(
            "INSERT INTO provider_markets (venue_id, provider_market_key, event_id, mapping_version, mapping_state) "
            "VALUES (%s, 'second-market', %s, 1, 'mapped') RETURNING id",
            (venue_id, event_id),
        ).fetchone()[0]
        conn.execute(
            "INSERT INTO response_markets "
            "(derivation_id, poll_response_id, provider_market_key, venue_id, parser_version, enumerated_at, is_resp_derived) "
            "VALUES (%s, %s, 'second-market', %s, 1, %s, true)",
            (did, response_id, venue_id, rows.T1),
        )
        conn.execute(
            "INSERT INTO market_derivations "
            "(derivation_id, poll_response_id, provider_market_id, provider_market_key, venue_id, status, processed_at, is_resp_derived) "
            "VALUES (%s, %s, %s, 'second-market', %s, 'derived', %s, true)",
            (did, response_id, other_market, venue_id, rows.T1),
        )
        with pytest.raises(psycopg.errors.ForeignKeyViolation) as mismatch:
            conn.execute(
                "INSERT INTO market_snapshots "
                "(derivation_id, session_id, poll_response_id, provider_market_id, venue_id, provider_market_key, "
                "event_id, mapping_version, transform_version, is_derived, received_ts, ordering_basis, outcome_set_state) "
                "VALUES (%s, %s, %s, %s, %s, 'second-market', %s, 1, 1, true, %s, 'received_ts', 'complete')",
                (did, sid, response_id, other_market, other_venue, event_id, rows.T1),
            )
        assert (
            mismatch.value.diag.constraint_name == "market_snapshots_poll_response_id_venue_id_fkey"
        )
        assert venue_id != other_venue


@pytest.mark.path("42", "rejection")
def test_quote_confirmation_must_name_the_snapshot_response(database_at):
    url = database_at(REV)
    with connect(url, autocommit=True) as conn:
        data = _mapped_snapshot(conn)
        sid, response_id, _, did, _, _, outcomes, snapshot_id = data
        _membership(conn, data, "home")
        other_sid, other_response, _ = _captured(conn)
        assert other_sid != sid
        with pytest.raises(psycopg.errors.ForeignKeyViolation) as mismatch:
            conn.execute(
                "INSERT INTO quote_confirmations "
                "(derivation_id, session_id, market_snapshot_id, canonical_outcome_id, poll_response_id, confirmed_at, value_changed) "
                "VALUES (%s, %s, %s, %s, %s, %s, true)",
                (did, sid, snapshot_id, outcomes["home"], other_response, rows.T2),
            )
        assert (
            mismatch.value.diag.constraint_name
            == "quote_confirmations_market_snapshot_id_poll_response_id_fkey"
        )
        accepted = conn.execute(
            "INSERT INTO quote_confirmations "
            "(derivation_id, session_id, market_snapshot_id, canonical_outcome_id, poll_response_id, confirmed_at, value_changed) "
            "VALUES (%s, %s, %s, %s, %s, %s, false) RETURNING id",
            (did, sid, snapshot_id, outcomes["home"], response_id, rows.T2),
        ).fetchone()[0]
        assert accepted


@pytest.mark.path("46", "rejection")
def test_outcome_membership_must_follow_the_approved_provider_outcome_map(database_at):
    url = database_at(REV)
    with connect(url, autocommit=True) as conn:
        data = _mapped_snapshot(conn)
        with pytest.raises(psycopg.errors.ForeignKeyViolation) as mismatch:
            _membership(conn, data, "away", mapped_key="H")
        assert mismatch.value.diag.constraint_name == "fk_outcome_quotes_approved_mapping"
        accepted = _membership(conn, data, "home", mapped_key="H")
        assert accepted


@pytest.mark.path("45", "rejection")
def test_parser_market_enumeration_is_append_only(database_at):
    url = database_at(REV)
    with connect(url, autocommit=True) as conn:
        data = _mapped_snapshot(conn)
        _, response_id, _, did, _, _, _, _ = data
        with pytest.raises(psycopg.errors.RestrictViolation, match="immutable"):
            conn.execute(
                "UPDATE response_markets SET parser_version = 2 WHERE derivation_id = %s AND poll_response_id = %s",
                (did, response_id),
            )
