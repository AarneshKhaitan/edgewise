"""Repeatable parsing of retained response bytes and parser-versioned market enumeration.

Parsing is deliberately detached from capture: this module accepts the exact retained body and
never rewrites it. Enumeration is committed in its own transaction before market accounting so
the database can enforce the source set against which completion is checked.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

import psycopg
from psycopg.pq import TransactionStatus

from app.ingest.identity import observation_identity_v2, quote_digest_v2
from app.ingest.normalise import TRANSFORMS, normalise_market
from app.ingest.protocol import (
    Adapter,
    AdapterError,
    EmptyOrderBook,
    ParsedMarket,
    RawResponse,
    RequestSpec,
)


@dataclass(frozen=True)
class ParsedResponse:
    status: str
    exclusion_reason: str | None
    markets: tuple[ParsedMarket, ...]


def parse_retained_response(
    adapter: Adapter, request: RequestSpec, response: RawResponse
) -> ParsedResponse:
    """Parse retained bytes without mutation; malformed and empty responses are accounted for."""
    try:
        markets = tuple(adapter.parse_response(request, response))
    except EmptyOrderBook:
        return ParsedResponse("excluded", "empty_order_book", ())
    except (AdapterError, ValueError, UnicodeError):
        return ParsedResponse("excluded", "malformed_payload", ())
    if not markets:
        return ParsedResponse("excluded", "no_markets_in_payload", ())
    keys = [market.provider_market_key for market in markets]
    if any(not key for key in keys) or len(set(keys)) != len(keys):
        return ParsedResponse("excluded", "malformed_payload", ())
    return ParsedResponse("derived", None, markets)


def record_response_enumeration(
    conn: psycopg.Connection,
    *,
    derivation_id: int,
    session_id: int,
    response_id: int,
    venue_id: int,
    parser_version: int,
    parsed: ParsedResponse,
    processed_at: datetime,
) -> tuple[str, ...]:
    """Persist one response decision and its complete market source set atomically.

    The function requires an idle connection: a nested savepoint would return before the
    enumeration was durable and allow market accounting to start in the same outer transaction.
    """
    if conn.info.transaction_status != TransactionStatus.IDLE:
        raise RuntimeError("response enumeration must commit before market accounting")
    if parser_version <= 0:
        raise ValueError("parser_version must be positive")
    if parsed.status not in ("derived", "excluded"):
        raise ValueError("unknown response derivation status")
    if (parsed.status == "excluded") != (parsed.exclusion_reason is not None):
        raise ValueError("response exclusion status and reason disagree")
    if parsed.status == "derived" and not parsed.markets:
        raise ValueError("a derived response must enumerate at least one market")
    if parsed.status == "excluded" and parsed.markets:
        raise ValueError("an excluded response cannot enumerate markets")

    keys = tuple(market.provider_market_key for market in parsed.markets)
    if any(not key for key in keys) or len(set(keys)) != len(keys):
        raise ValueError("market enumeration keys must be non-empty and unique")
    with conn.transaction():
        conn.execute(
            "INSERT INTO response_derivations "
            "(derivation_id, session_id, poll_response_id, status, exclusion_reason, processed_at) "
            "VALUES (%s, %s, %s, %s, %s, %s)",
            (
                derivation_id,
                session_id,
                response_id,
                parsed.status,
                parsed.exclusion_reason,
                processed_at,
            ),
        )
        for key in keys:
            conn.execute(
                "INSERT INTO response_markets "
                "(derivation_id, poll_response_id, provider_market_key, venue_id, parser_version, enumerated_at, is_resp_derived) "
                "VALUES (%s, %s, %s, %s, %s, %s, true)",
                (derivation_id, response_id, key, venue_id, parser_version, processed_at),
            )
    return keys


def derive_enumerated_market(
    conn: psycopg.Connection,
    *,
    derivation_id: int,
    session_id: int,
    response_id: int,
    venue_id: int,
    market: ParsedMarket,
    mapping_version: int,
    transform_version: int,
    received_at: datetime,
    processed_at: datetime,
) -> str:
    """Map and persist one already-enumerated market, or record its exclusion reason.

    The mapping rows are controlled inputs (G2), never inferred or inserted here. A market that
    has no approved provider-market row is an operational error: inventing that row would turn
    an unknown provider key into an unreviewed mapping.
    """
    if conn.info.transaction_status != TransactionStatus.IDLE:
        raise RuntimeError("market derivation must run after parser enumeration commits")
    if transform_version not in TRANSFORMS:
        raise ValueError(f"unsupported transform version {transform_version}")
    with conn.transaction():
        provider_market = conn.execute(
            "SELECT id, event_id, mapping_state FROM provider_markets "
            "WHERE venue_id = %s AND provider_market_key = %s AND mapping_version = %s",
            (venue_id, market.provider_market_key, mapping_version),
        ).fetchone()
        if provider_market is None:
            raise LookupError(
                f"provider market {market.provider_market_key!r} has no controlled mapping row "
                f"for venue {venue_id} version {mapping_version}"
            )
        provider_market_id, event_id, mapping_state = provider_market
        outcome_rows = conn.execute(
            "SELECT provider_outcome_key, canonical_outcome_id FROM venue_outcome_map "
            "WHERE provider_market_id = %s AND mapping_version = %s",
            (provider_market_id, mapping_version),
        ).fetchall()
        outcome_mapping = {
            provider_key: canonical_id for provider_key, canonical_id in outcome_rows
        }
        expected = (
            {
                row[0]
                for row in conn.execute(
                    "SELECT id FROM canonical_outcomes WHERE event_id = %s AND retired_at IS NULL",
                    (event_id,),
                ).fetchall()
            }
            if event_id is not None
            else set()
        )
        result = normalise_market(
            market,
            mapping_state=mapping_state,
            mapping_version=mapping_version,
            outcome_mapping=outcome_mapping,
            expected_canonical_outcomes=expected,
            transform_version=transform_version,
        )
        conn.execute(
            "INSERT INTO market_derivations "
            "(derivation_id, poll_response_id, provider_market_id, provider_market_key, venue_id, status, "
            "exclusion_reason, processed_at, is_resp_derived) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, true)",
            (
                derivation_id,
                response_id,
                provider_market_id,
                market.provider_market_key,
                venue_id,
                result.state,
                result.exclusion_reason,
                processed_at,
            ),
        )
        if result.state == "excluded":
            return result.exclusion_reason or "unsupported_price_format"

        snapshot_id = conn.execute(
            "INSERT INTO market_snapshots "
            "(derivation_id, session_id, poll_response_id, provider_market_id, venue_id, provider_market_key, "
            "event_id, mapping_version, transform_version, is_derived, received_ts, provider_ts, ordering_basis, "
            "outcome_set_state, exclusion_reason) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, true, %s, %s, %s, 'complete', NULL) "
            "RETURNING id",
            (
                derivation_id,
                session_id,
                response_id,
                provider_market_id,
                venue_id,
                market.provider_market_key,
                event_id,
                mapping_version,
                transform_version,
                received_at,
                market.provider_ts,
                "provider_ts" if market.provider_ts is not None else "received_ts",
            ),
        ).fetchone()[0]
        market_outcomes = {item.provider_outcome_key: item for item in market.outcomes}
        derived_rows = []
        for outcome in result.outcomes:
            parsed = market_outcomes[outcome.provider_outcome_key]
            quote_fields = {
                "price_format": outcome.price_format,
                "decimal_odds": outcome.decimal_odds,
                "bid": outcome.bid,
                "ask": outcome.ask,
                "last": outcome.last,
                "depth": outcome.depth,
            }
            identity = observation_identity_v2(
                venue_id=venue_id,
                provider_market_key=market.provider_market_key,
                canonical_outcome_id=outcome.canonical_outcome_id,
                provider_ts=market.provider_ts,
                **quote_fields,
            )
            digest = quote_digest_v2(**quote_fields)
            previous = conn.execute(
                "SELECT observation_identity FROM venue_observations "
                "WHERE venue_id = %s AND provider_market_key = %s AND canonical_outcome_id = %s "
                "ORDER BY first_seen_at DESC, id DESC LIMIT 1",
                (venue_id, market.provider_market_key, outcome.canonical_outcome_id),
            ).fetchone()
            inserted_observation = conn.execute(
                "INSERT INTO venue_observations "
                "(venue_id, provider_market_key, canonical_outcome_id, provider_outcome_key, provider_ts, price_format, "
                "decimal_odds, bid, ask, last, depth, quote_digest, identity_version, observation_identity, "
                "first_seen_response_id, first_seen_at) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 2, %s, %s, %s) "
                "ON CONFLICT (identity_version, observation_identity) DO NOTHING RETURNING id",
                (
                    venue_id,
                    market.provider_market_key,
                    outcome.canonical_outcome_id,
                    parsed.provider_outcome_key,
                    market.provider_ts,
                    outcome.price_format,
                    outcome.decimal_odds,
                    outcome.bid,
                    outcome.ask,
                    outcome.last,
                    outcome.depth,
                    digest,
                    identity,
                    response_id,
                    received_at,
                ),
            ).fetchone()
            if inserted_observation is None:
                observation_id = conn.execute(
                    "SELECT id FROM venue_observations WHERE identity_version = 2 AND observation_identity = %s",
                    (identity,),
                ).fetchone()[0]
            else:
                observation_id = inserted_observation[0]
            conn.execute(
                "INSERT INTO outcome_quotes "
                "(market_snapshot_id, canonical_outcome_id, venue_observation_id, venue_id, provider_market_key, "
                "provider_market_id, provider_outcome_key, event_id) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                (
                    snapshot_id,
                    outcome.canonical_outcome_id,
                    observation_id,
                    venue_id,
                    market.provider_market_key,
                    provider_market_id,
                    outcome.provider_outcome_key,
                    event_id,
                ),
            )
            derived_rows.append((outcome, previous is not None and previous[0] != identity))

        # The database de-vig trigger counts the whole membership set. Write all memberships
        # before the first derived quote so an early outcome cannot masquerade as full coverage.
        for outcome, changed in derived_rows:
            conn.execute(
                "INSERT INTO derived_quotes "
                "(market_snapshot_id, canonical_outcome_id, raw_implied, overround, implied_probability, transform_version) "
                "VALUES (%s, %s, %s, %s, %s, %s)",
                (
                    snapshot_id,
                    outcome.canonical_outcome_id,
                    outcome.raw_implied,
                    result.overround,
                    outcome.implied_probability,
                    transform_version,
                ),
            )
            conn.execute(
                "INSERT INTO quote_confirmations "
                "(derivation_id, session_id, market_snapshot_id, canonical_outcome_id, poll_response_id, confirmed_at, value_changed) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s)",
                (
                    derivation_id,
                    session_id,
                    snapshot_id,
                    outcome.canonical_outcome_id,
                    response_id,
                    received_at,
                    changed,
                ),
            )
    return "derived"
