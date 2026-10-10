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

from app.ingest.protocol import Adapter, AdapterError, ParsedMarket, RawResponse, RequestSpec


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
            (derivation_id, session_id, response_id, parsed.status, parsed.exclusion_reason, processed_at),
        )
        for key in keys:
            conn.execute(
                "INSERT INTO response_markets "
                "(derivation_id, poll_response_id, provider_market_key, venue_id, parser_version, enumerated_at, is_resp_derived) "
                "VALUES (%s, %s, %s, %s, %s, %s, true)",
                (derivation_id, response_id, key, venue_id, parser_version, processed_at),
            )
    return keys
