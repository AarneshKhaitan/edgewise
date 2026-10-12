"""Explicitly invoked, low-ceiling G1 schema/availability measurement.

Importing this module never creates an HTTP client or makes a provider request. The command is
deliberately separate from the normal ingest worker and does not persist raw provider payloads.
"""

from __future__ import annotations

import argparse
import asyncio
import json
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from app.core.config import Settings, load_settings
from app.ingest.capture import redact_url
from app.ingest.http_transport import AsyncHttpTransport, TransportResult
from app.ingest.protocol import (
    AdapterContext,
    AdapterError,
    RawResponse,
    RequestSpec,
    TransportError,
)
from app.ingest.providers import KalshiAdapter, OddsApiAdapter, PolymarketAdapter

PROBE_HARD_CEILING = 6
POLYMARKET_TERMS = "https://docs.polymarket.com/getting-started/api"
KALSHI_TERMS = "https://docs.kalshi.com/getting_started/quick_start_market_data"
ODDS_TERMS = "https://the-odds-api.com/liveapi/guides/v4/"


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _json(body: bytes) -> Any:
    try:
        return json.loads(body)
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None


def _shape(document: Any) -> dict[str, Any]:
    if isinstance(document, list):
        first = document[0] if document else None
        return {
            "root_type": "array",
            "items": len(document),
            "first_item_keys": sorted(first) if isinstance(first, dict) else [],
        }
    return {
        "root_type": type(document).__name__,
        "keys": sorted(document) if isinstance(document, dict) else [],
    }


def _request_evidence_metadata(provider: str, request: RequestSpec, adapter) -> dict[str, Any]:
    """Return only fixed, reviewable request metadata; never serialize raw RequestSpec fields."""
    if provider == "the-odds-api":
        safe_endpoint = f"https://api.the-odds-api.com/v4/sports/{adapter.sport}/odds"
        return {
            "endpoint": safe_endpoint,
            "request_parameters": {
                "sport": adapter.sport,
                "region": adapter.region,
                "market": adapter.market,
                "odds_format": "decimal",
            },
        }

    if provider == "polymarket":
        host = (
            "gamma-api.polymarket.com"
            if request.request_id == "polymarket-discovery"
            else "clob.polymarket.com"
        )
        path = "/markets" if request.request_id == "polymarket-discovery" else "/book"
    else:
        host = "external-api.kalshi.com"
        path = (
            "/trade-api/v2/markets"
            if request.request_id == "kalshi-discovery"
            else "/trade-api/v2/markets/{market}/orderbook"
        )
    safe_endpoint = f"https://{host}{path}"
    allowed_values = (
        {
            "closed": {"true", "false"},
            "limit": {"1", "5", "10", "20"},
            "order": {"updatedAt"},
            "ascending": {"true", "false"},
        }
        if provider == "polymarket"
        else {"limit": {"1", "5", "10", "20"}, "status": {"open"}}
    )
    safe_parameters = {
        key: value
        for key, value in request.params.items()
        if key in allowed_values and value in allowed_values[key]
    }
    return {"endpoint": safe_endpoint, "request_parameters": safe_parameters}


def _safe_probe_headers(provider: str, headers: dict[str, str]) -> dict[str, str]:
    allowed = (
        {"x-requests-remaining", "x-requests-used", "x-requests-last"}
        if provider == "the-odds-api"
        else {"retry-after", "x-ratelimit-limit", "x-ratelimit-remaining", "x-ratelimit-reset"}
    )
    return {
        key.lower(): value
        for key, value in headers.items()
        if key.lower() in allowed and value.isdigit() and len(value) <= 12
    }


def _evidence_fields(provider: str, document: Any, request: RequestSpec) -> dict[str, Any]:
    """Extract allow-listed metadata, never copy whole response objects into the report."""
    if provider == "polymarket":
        if isinstance(document, dict) and isinstance(document.get("bids"), list):
            bids, asks = document.get("bids", []), document.get("asks", [])
            valid_bids = [
                row for row in bids if isinstance(row, dict) and row.get("price") is not None
            ]
            valid_asks = [
                row for row in asks if isinstance(row, dict) and row.get("price") is not None
            ]
            return {
                "market_identifiers": [str(document.get("market"))]
                if document.get("market")
                else [],
                "outcome_identifiers": [
                    str(document.get("asset_id") or request.params.get("token_id"))
                ],
                "best_bid": max(valid_bids, key=lambda row: float(row["price"])).get("price")
                if valid_bids
                else None,
                "best_ask": min(valid_asks, key=lambda row: float(row["price"])).get("price")
                if valid_asks
                else None,
                "last_trade": document.get("lastTradePrice"),
                "available_depth": sum(
                    float(row.get("size", 0)) for row in (*valid_bids, *valid_asks)
                ),
                "source_timestamps": [str(document["timestamp"])]
                if document.get("timestamp") is not None
                else [],
            }
        rows = document if isinstance(document, list) else []
        first = rows[0] if rows and isinstance(rows[0], dict) else {}
        return {
            "market_identifiers": [
                str(row.get("conditionId") or row.get("id"))
                for row in rows[:5]
                if isinstance(row, dict)
            ],
            "event_identifiers": [
                str(row.get("eventId"))
                for row in rows[:5]
                if isinstance(row, dict) and row.get("eventId")
            ],
            "outcome_names": first.get("outcomes")
            if isinstance(first.get("outcomes"), list)
            else _parse_json_array(first.get("outcomes")),
            "source_timestamps": [
                str(first[key]) for key in ("updatedAt", "endDateIso") if first.get(key)
            ],
            "settlement_wording": _text(first.get("description"), first.get("resolutionSource")),
        }
    if provider == "kalshi":
        if isinstance(document, dict) and isinstance(document.get("orderbook_fp"), dict):
            book = document["orderbook_fp"]
            yes, no = book.get("yes_dollars", []), book.get("no_dollars", [])
            yes_levels = [row for row in yes if isinstance(row, list) and len(row) == 2]
            no_levels = [row for row in no if isinstance(row, list) and len(row) == 2]
            yes_bid = max((float(row[0]) for row in yes_levels), default=None)
            no_bid = max((float(row[0]) for row in no_levels), default=None)
            return {
                "market_identifiers": [request.url.split("/markets/", 1)[-1].split("/", 1)[0]],
                "yes_bid": yes_bid,
                "yes_ask_equivalent": 1 - no_bid if no_bid is not None else None,
                "yes_depth": sum(float(row[1]) for row in yes_levels),
                "no_depth": sum(float(row[1]) for row in no_levels),
                "source_timestamps": [],
            }
        rows = document.get("markets", []) if isinstance(document, dict) else []
        first = rows[0] if rows and isinstance(rows[0], dict) else {}
        return {
            "market_identifiers": [
                str(row.get("ticker"))
                for row in rows[:5]
                if isinstance(row, dict) and row.get("ticker")
            ],
            "event_identifiers": [
                str(row.get("event_ticker"))
                for row in rows[:5]
                if isinstance(row, dict) and row.get("event_ticker")
            ],
            "source_timestamps": [
                str(first[key])
                for key in ("updated_time", "close_time", "expiration_time")
                if first.get(key)
            ],
            "settlement_wording": _text(
                first.get("rules_primary"), first.get("rules_secondary"), first.get("title")
            ),
        }
    events = document if isinstance(document, list) else []
    return {
        "event_identifiers": [
            str(row.get("id")) for row in events[:10] if isinstance(row, dict) and row.get("id")
        ],
        "source_timestamps": sorted(
            {
                str(book.get("last_update"))
                for event in events
                if isinstance(event, dict)
                for book in event.get("bookmakers", [])
                if isinstance(book, dict) and book.get("last_update")
            }
        ),
        "scheduled_event_times": sorted(
            {
                str(event.get("commence_time"))
                for event in events
                if isinstance(event, dict) and event.get("commence_time")
            }
        ),
        "bookmaker_keys": sorted(
            {
                str(book.get("key"))
                for event in events
                if isinstance(event, dict)
                for book in event.get("bookmakers", [])
                if isinstance(book, dict) and book.get("key")
            }
        ),
        "outcome_names": sorted(
            {
                str(outcome.get("name"))
                for event in events
                if isinstance(event, dict)
                for book in event.get("bookmakers", [])
                if isinstance(book, dict)
                for market in book.get("markets", [])
                if isinstance(market, dict) and market.get("key") == "h2h"
                for outcome in market.get("outcomes", [])
                if isinstance(outcome, dict) and outcome.get("name")
            }
        ),
        "settlement_wording": "Not provided by the current-odds response; requires independent settlement review.",
    }


def _parse_json_array(value: Any) -> Any:
    if not isinstance(value, str):
        return []
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError:
        return []
    return parsed if isinstance(parsed, list) else []


def _text(*values: Any, limit: int = 1200) -> list[str]:
    return [
        str(value).strip()[:limit] for value in values if isinstance(value, str) and value.strip()
    ]


def _candidate_overlap(records: list[dict[str, Any]]) -> list[str]:
    """Return only exact participant-string candidates; never imply settlement equivalence."""
    odds_record = next((row for row in records if row.get("provider") == "the-odds-api"), {})
    odds_names = set(odds_record.get("observed", {}).get("outcome_names", []))
    candidates = []
    for record in records:
        if record.get("provider") == "the-odds-api":
            continue
        text = " ".join(record.get("observed", {}).get("settlement_wording", [])).casefold()
        for name in odds_names:
            if len(name) >= 4 and name.casefold() in text:
                candidates.append(name)
    return sorted(set(candidates))


async def run_probe(
    *,
    settings: Settings,
    sport: str,
    ceiling: int,
    sender=None,
) -> dict[str, Any]:
    if not 1 <= ceiling <= PROBE_HARD_CEILING:
        raise ValueError(f"attempt ceiling must be between 1 and hard max {PROBE_HARD_CEILING}")
    if not sport.strip():
        raise ValueError("one explicit Odds API sport key is required")
    if settings.odds_api_key is None or not settings.odds_api_key.get_secret_value():
        raise ValueError("EDGEWISE_ODDS_API_KEY is required for the configured bounded G1 probe")
    odds_key = settings.odds_api_key.get_secret_value()
    http_sender = sender
    owned_client = None
    if http_sender is None:
        owned_client = httpx.AsyncClient(follow_redirects=False)
        http_sender = owned_client
    transport = AsyncHttpTransport(http_sender)
    records: list[dict[str, Any]] = []
    calls = 0

    async def call(
        provider: str, terms: str, adapter, request: RequestSpec, *, key: str | None = None
    ) -> RawResponse | None:
        nonlocal calls
        if calls >= ceiling:
            return None
        calls += 1
        requested = _utc_now()
        started_at = datetime.now(UTC)
        try:
            result: TransportResult = await transport.send(request, odds_api_key=key)
        except TransportError as exc:
            records.append(
                {
                    "provider": provider,
                    **_request_evidence_metadata(provider, request, adapter),
                    "official_source": terms,
                    "requested_at": requested,
                    "response_at": _utc_now(),
                    "latency_ms": max(
                        0, int((datetime.now(UTC) - started_at).total_seconds() * 1000)
                    ),
                    "status": None,
                    "headers": {},
                    "outcome": "transport_error",
                    "error_category": exc.category,
                }
            )
            return None
        doc = _json(result.response.body)
        parser_error = None
        if 200 <= result.response.status < 300:
            try:
                parsed = adapter.parse_response(request, result.response)
            except (AdapterError, ValueError) as exc:
                parsed, parser_error = (), type(exc).__name__
        else:
            parsed = ()
        status = result.response.status
        if status == 429:
            outcome, error_category = "http_429", "http_429"
        elif 400 <= status < 500:
            outcome, error_category = "http_4xx", "http_4xx"
        elif 500 <= status < 600:
            outcome, error_category = "http_5xx", "http_5xx"
        elif 300 <= status < 400:
            outcome, error_category = "redirect_rejected", "redirect_rejected"
        elif parser_error == "EmptyOrderBook":
            outcome, error_category = "empty_order_book", "empty_order_book"
        elif parser_error:
            outcome, error_category = "malformed_response", "malformed_response"
        else:
            outcome, error_category = "http_ok", None
        entry = {
            "provider": provider,
            **_request_evidence_metadata(provider, request, adapter),
            "official_source": terms,
            "access_mode": "public unauthenticated GET"
            if provider != "the-odds-api"
            else "read-only API key via local environment",
            "requested_at": requested,
            "response_at": result.response.received_at.isoformat(timespec="milliseconds").replace(
                "+00:00", "Z"
            ),
            "latency_ms": result.latency_ms,
            "status": status,
            "headers": _safe_probe_headers(provider, dict(result.response.headers)),
            "outcome": outcome,
            "error_category": error_category,
            "data_shape": _shape(doc) if 200 <= status < 300 else None,
            "observed": _evidence_fields(provider, doc, request)
            if 200 <= status < 300 and parser_error is None
            else {},
            "parsed_market_count": len(parsed),
        }
        records.append(entry)
        return result.response

    try:
        pm = PolymarketAdapter()
        pm_discovery = pm.request_plan(AdapterContext("", ""))[0]
        pm_response = await call(
            "polymarket",
            POLYMARKET_TERMS,
            pm,
            replace(pm_discovery, params={"limit": "5", "closed": "false"}),
        )
        kalshi = KalshiAdapter()
        kalshi_discovery = kalshi.request_plan(AdapterContext("", ""))[0]
        kalshi_discovery = replace(kalshi_discovery, params={"limit": "5", "status": "open"})
        kalshi_response = await call("kalshi", KALSHI_TERMS, kalshi, kalshi_discovery)
        odds = OddsApiAdapter(sport=sport, region="us", market="h2h")
        odds_spec = odds.request_plan(AdapterContext("", ""))[0]
        await call("the-odds-api", ODDS_TERMS, odds, odds_spec, key=odds_key)

        # The first three attempts are always the three provider discovery/current-odds
        # reads. Optional depth requests consume only the remaining explicitly supplied cap.
        if pm_response is not None and 200 <= pm_response.status < 300 and calls < ceiling:
            try:
                markets = pm.parse_response(pm_discovery, pm_response)
            except (AdapterError, ValueError):
                markets = ()
            first = next((outcome for market in markets for outcome in market.outcomes), None)
            if first:
                book_spec = replace(
                    pm.request_plan(AdapterContext("", "", first.provider_outcome_key))[0],
                    context={"outcome_name": first.name},
                )
                await call("polymarket", POLYMARKET_TERMS, pm, book_spec)

        if kalshi_response is not None and 200 <= kalshi_response.status < 300 and calls < ceiling:
            try:
                parsed_markets = kalshi.parse_response(kalshi_discovery, kalshi_response)
            except (AdapterError, ValueError):
                parsed_markets = ()
            if parsed_markets:
                book_spec = kalshi.request_plan(
                    AdapterContext("", "", parsed_markets[0].provider_market_key)
                )[0]
                await call("kalshi", KALSHI_TERMS, kalshi, book_spec)
    finally:
        if owned_client is not None:
            await owned_client.aclose()

    cost_values = [
        int(row["headers"]["x-requests-last"])
        for row in records
        if row.get("provider") == "the-odds-api"
        and str(row.get("headers", {}).get("x-requests-last", "")).isdigit()
    ]
    report = {
        "report_type": "G1 bounded provider measurement",
        "generated_at": _utc_now(),
        "scope": {
            "sport": sport,
            "region": "us",
            "market": "h2h",
            "max_attempts": ceiling,
            "attempts_consumed": calls,
        },
        "odds_api_credits_used": sum(cost_values) if cost_values else None,
        "status": "measurement_only; gates not approved",
        "requests": records,
        "candidate_overlap": {
            "participant_names": _candidate_overlap(records),
            "interpretation": "Candidate strings only; settlement equivalence and mapping require human review.",
        },
        "exclusions": [
            "No raw response body is copied into the report.",
            "No event is mapped or asserted comparable by this probe.",
        ],
    }
    return report


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Run a manual, bounded, read-only G1 provider probe."
    )
    parser.add_argument("--g1-probe", action="store_true", help="select the isolated G1 probe")
    parser.add_argument("--execute", action="store_true", help="confirm real provider reads")
    parser.add_argument(
        "--max-attempts",
        type=int,
        required=True,
        help=f"explicit ceiling, hard max {PROBE_HARD_CEILING}",
    )
    parser.add_argument(
        "--sport", default="soccer_epl", help="one Odds API sport key (default: soccer_epl)"
    )
    parser.add_argument(
        "--report", type=Path, required=True, help="redacted JSON evidence report destination"
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if not args.g1_probe:
        raise SystemExit("select --g1-probe")
    if not args.execute:
        raise SystemExit("provider calls refused: pass --execute explicitly")
    if not 1 <= args.max_attempts <= PROBE_HARD_CEILING:
        raise SystemExit(f"--max-attempts must be between 1 and {PROBE_HARD_CEILING}")
    if args.report.exists():
        raise SystemExit("report destination already exists; choose a new timestamped report path")
    settings = load_settings()
    if settings.environment != "development":
        raise SystemExit("G1 probe is restricted to EDGEWISE_ENVIRONMENT=development")
    report = asyncio.run(run_probe(settings=settings, sport=args.sport, ceiling=args.max_attempts))
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(
        json.dumps(
            {
                "report": str(args.report),
                "attempts_consumed": report["scope"]["attempts_consumed"],
                "ceiling": args.max_attempts,
                "status": report["status"],
            },
            sort_keys=True,
        )
    )
    return 0
