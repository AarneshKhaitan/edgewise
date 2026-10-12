"""Explicit, bounded public-market discovery for human comparability review.

This module is never invoked by import, tests, ordinary workers, or API startup. It stores only
allow-listed metadata; provider response bodies are parsed in memory and are not written.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
from dataclasses import replace
from pathlib import Path
from typing import Any

import httpx

from app.ingest.g1_probe import (
    KALSHI_TERMS,
    POLYMARKET_TERMS,
    _json,
    _request_evidence_metadata,
    _safe_probe_headers,
    _shape,
    _text,
    _utc_now,
)
from app.ingest.http_transport import AsyncHttpTransport
from app.ingest.protocol import (
    AdapterContext,
    AdapterError,
    EmptyOrderBook,
    RequestSpec,
    TransportError,
)
from app.ingest.providers import KalshiAdapter, PolymarketAdapter

DISCOVERY_HARD_CEILING = 12
DISCOVERY_MAX_CANDIDATES = 5
_STOP_WORDS = frozenset(
    [
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "can",
        "championship",
        "final",
        "for",
        "from",
        "game",
        "in",
        "is",
        "it",
        "league",
        "match",
        "of",
        "on",
        "or",
        "the",
        "this",
        "to",
        "vs",
        "was",
        "will",
        "win",
        "winner",
        "would",
    ]
)


def _status_outcome(status: int, parser_error: str | None) -> tuple[str, str | None]:
    if status == 429:
        return "http_429", "http_429"
    if 400 <= status < 500:
        return "http_4xx", "http_4xx"
    if 500 <= status < 600:
        return "http_5xx", "http_5xx"
    if 300 <= status < 400:
        return "redirect_rejected", "redirect_rejected"
    if parser_error == "empty_order_book":
        return "empty_order_book", "empty_order_book"
    if parser_error:
        return "malformed_response", "malformed_response"
    return "http_ok", None


def _normal_title(value: str) -> str:
    return " ".join(value.casefold().split())


def _candidate_terms(candidate: dict[str, Any]) -> set[str]:
    text = " ".join([candidate.get("title", ""), *candidate.get("outcome_names", [])]).casefold()
    return {
        token
        for token in re.findall(r"[a-z][a-z0-9]+", text)
        if token not in _STOP_WORDS and len(token) >= 4
    }


def compare_candidates(
    polymarket: list[dict[str, Any]], kalshi: list[dict[str, Any]]
) -> dict[str, Any]:
    """Suggest lexical candidates for human review; never create mapping decisions."""
    exact: list[dict[str, Any]] = []
    possible: list[dict[str, Any]] = []
    matched_pm: set[str] = set()
    matched_kalshi: set[str] = set()
    for pm in polymarket:
        pm_id = pm["provider_market_id"]
        for ks in kalshi:
            ks_id = ks["provider_market_id"]
            if _normal_title(pm["title"]) == _normal_title(ks["title"]):
                exact.append(
                    {
                        "polymarket_market_id": pm_id,
                        "kalshi_market_id": ks_id,
                        "basis": "same title after case/whitespace normalization",
                        "automatic_mapping": False,
                    }
                )
                matched_pm.add(pm_id)
                matched_kalshi.add(ks_id)
                continue
            shared = sorted(_candidate_terms(pm) & _candidate_terms(ks))
            if shared:
                possible.append(
                    {
                        "polymarket_market_id": pm_id,
                        "kalshi_market_id": ks_id,
                        "shared_exact_terms": shared,
                        "basis": "exact lexical overlap only; human review required",
                        "automatic_mapping": False,
                    }
                )
                matched_pm.add(pm_id)
                matched_kalshi.add(ks_id)

    no_match = [
        {
            "provider": "polymarket",
            "provider_market_id": c["provider_market_id"],
            "title": c["title"],
        }
        for c in polymarket
        if c["provider_market_id"] not in matched_pm
    ] + [
        {"provider": "kalshi", "provider_market_id": c["provider_market_id"], "title": c["title"]}
        for c in kalshi
        if c["provider_market_id"] not in matched_kalshi
    ]
    return {
        "method": "exact normalized title; possible only from shared exact tokens",
        "automatic_mapping": False,
        "exact_matches": exact,
        "possible_matches_needing_human_review": possible,
        "no_match_cases": no_match,
    }


def _provider_row_fields(provider: str, row: dict[str, Any], market) -> dict[str, Any]:
    if provider == "polymarket":
        outcomes = [
            {
                "provider_outcome_id": outcome.provider_outcome_key,
                "name": outcome.name,
                "discovery_price": outcome.price,
            }
            for outcome in market.outcomes
        ]
        event_ids = []
        if row.get("eventId"):
            event_ids.append(str(row["eventId"]))
        nested_events = row.get("events")
        if isinstance(nested_events, list):
            event_ids.extend(
                str(event["id"])
                for event in nested_events
                if isinstance(event, dict) and event.get("id")
            )
        return {
            "provider_event_ids": sorted(set(event_ids)),
            "provider_market_id": market.provider_market_key,
            "title": market.name[:500],
            "outcome_names": [outcome["name"] for outcome in outcomes],
            "outcomes": outcomes,
            "settlement_wording": _text(row.get("description"), row.get("resolutionSource")),
            "source_timestamps": [
                str(row[key]) for key in ("updatedAt", "endDateIso") if row.get(key)
            ],
            "discovery_quote_availability": {
                "price": sum(outcome.price is not None for outcome in market.outcomes),
                "bid": sum(outcome.bid is not None for outcome in market.outcomes),
                "ask": sum(outcome.ask is not None for outcome in market.outcomes),
                "depth": sum(outcome.depth is not None for outcome in market.outcomes),
            },
        }

    outcome_names = [
        str(row.get("yes_sub_title") or "YES"),
        str(row.get("no_sub_title") or "NO"),
    ]
    bid = row.get("yes_bid_dollars")
    ask = row.get("yes_ask_dollars")
    return {
        "provider_event_ids": [market.provider_event_key],
        "provider_market_id": market.provider_market_key,
        "title": market.name[:500],
        "outcome_names": outcome_names,
        "outcomes": [
            {"provider_outcome_id": f"{market.provider_market_key}:YES", "name": outcome_names[0]},
            {"provider_outcome_id": f"{market.provider_market_key}:NO", "name": outcome_names[1]},
        ],
        "settlement_wording": _text(row.get("rules_primary"), row.get("rules_secondary")),
        "source_timestamps": [
            str(row[key])
            for key in ("updated_time", "close_time", "expiration_time")
            if row.get(key)
        ],
        "discovery_quote_availability": {
            "price": int(bid is not None or ask is not None),
            "bid": int(bid is not None),
            "ask": int(ask is not None),
            "depth": 0,
        },
    }


async def run_candidate_discovery(
    *,
    ceiling: int,
    candidates_per_provider: int = DISCOVERY_MAX_CANDIDATES,
    sender=None,
) -> dict[str, Any]:
    """Read bounded public discovery plus one outcome book per candidate from both venues."""
    if not 4 <= ceiling <= DISCOVERY_HARD_CEILING:
        raise ValueError(f"discovery ceiling must be between 4 and {DISCOVERY_HARD_CEILING}")
    if not 1 <= candidates_per_provider <= DISCOVERY_MAX_CANDIDATES:
        raise ValueError(f"candidate count must be between 1 and {DISCOVERY_MAX_CANDIDATES}")
    if ceiling < 2 + 2 * candidates_per_provider:
        raise ValueError(
            "attempt ceiling must cover both discovery requests and selected book reads"
        )

    owned_client = None
    if sender is None:
        owned_client = httpx.AsyncClient(verify=True, follow_redirects=False, trust_env=True)
        sender = owned_client
    transport = AsyncHttpTransport(sender)
    calls = 0
    requests: list[dict[str, Any]] = []
    candidates: dict[str, list[dict[str, Any]]] = {"polymarket": [], "kalshi": []}

    async def call(provider: str, terms: str, adapter, request: RequestSpec, *, label: str):
        nonlocal calls
        if calls >= ceiling:
            return None, None, None
        calls += 1
        requested_at = _utc_now()
        try:
            result = await transport.send(request)
        except TransportError as exc:
            requests.append(
                {
                    "attempt": calls,
                    "provider": provider,
                    "purpose": label,
                    "official_source": terms,
                    "access_mode": "public unauthenticated GET",
                    **_request_evidence_metadata(provider, request, adapter),
                    "requested_at": requested_at,
                    "response_at": _utc_now(),
                    "latency_ms": None,
                    "status": None,
                    "headers": {},
                    "outcome": "transport_error",
                    "error_category": exc.category,
                }
            )
            return None, None, None

        response = result.response
        document = _json(response.body)
        parser_error = None
        parsed = ()
        if 200 <= response.status < 300:
            try:
                parsed = adapter.parse_response(request, response)
            except EmptyOrderBook:
                parser_error = "empty_order_book"
            except (AdapterError, ValueError):
                parser_error = "malformed_response"
        outcome, error_category = _status_outcome(response.status, parser_error)
        requests.append(
            {
                "attempt": calls,
                "provider": provider,
                "purpose": label,
                "official_source": terms,
                "access_mode": "public unauthenticated GET",
                **_request_evidence_metadata(provider, request, adapter),
                "requested_at": requested_at,
                "response_at": response.received_at.isoformat(timespec="milliseconds").replace(
                    "+00:00", "Z"
                ),
                "latency_ms": result.latency_ms,
                "status": response.status,
                "headers": _safe_probe_headers(provider, dict(response.headers)),
                "outcome": outcome,
                "error_category": error_category,
                "data_shape": _shape(document) if 200 <= response.status < 300 else None,
                "parser_error": parser_error,
            }
        )
        return response, document, parsed

    async def discover_provider(provider: str, adapter, terms: str) -> None:
        requested_limit = str(candidates_per_provider)
        if provider == "polymarket":
            discovery = adapter.request_plan(AdapterContext("", ""))[0]
            discovery = replace(
                discovery,
                params={
                    "closed": "false",
                    "limit": requested_limit,
                    "order": "updatedAt",
                    "ascending": "false",
                },
            )
        else:
            discovery = replace(
                adapter.request_plan(AdapterContext("", ""))[0],
                params={"limit": requested_limit, "status": "open"},
            )
        response, document, parsed = await call(
            provider, terms, adapter, discovery, label="market_discovery"
        )
        if (
            response is None
            or not 200 <= response.status < 300
            or not isinstance(document, list if provider == "polymarket" else dict)
        ):
            return
        rows = document if provider == "polymarket" else document.get("markets", [])
        if not isinstance(rows, list):
            return
        by_market_id = {market.provider_market_key: market for market in parsed}
        for row in rows:
            if len(candidates[provider]) >= candidates_per_provider:
                break
            if not isinstance(row, dict):
                continue
            market_id = (
                str(row.get("conditionId") or row.get("id") or "")
                if provider == "polymarket"
                else str(row.get("ticker") or "")
            )
            market = by_market_id.get(market_id)
            if not market:
                continue
            candidate = _provider_row_fields(provider, row, market)
            candidate["provider"] = provider
            candidate["orderbook_sample"] = None
            candidates[provider].append(candidate)
            if provider == "polymarket":
                if not market.outcomes:
                    candidates[provider].pop()
                    continue
                selected = market.outcomes[0]
                book_request = replace(
                    adapter.request_plan(AdapterContext("", "", selected.provider_outcome_key))[0],
                    context={"outcome_name": selected.name},
                )
            else:
                book_request = adapter.request_plan(
                    AdapterContext("", "", market.provider_market_key)
                )[0]
            book_response, _book_document, book_parsed = await call(
                provider, terms, adapter, book_request, label="orderbook_sample"
            )
            book_outcomes = book_parsed[0].outcomes if book_response and book_parsed else ()
            candidate["orderbook_sample"] = {
                "sampled_outcome": selected.name if provider == "polymarket" else None,
                "status": book_response.status if book_response else None,
                "provider_timestamp": (
                    book_parsed[0].provider_ts.isoformat().replace("+00:00", "Z")
                    if book_parsed and book_parsed[0].provider_ts
                    else None
                ),
                "quotes": [
                    {
                        "outcome_name": outcome.name,
                        "price": outcome.price,
                        "bid": outcome.bid,
                        "ask": outcome.ask,
                        "last": outcome.last,
                        "depth": outcome.depth,
                        "bid_available": outcome.bid is not None,
                        "ask_available": outcome.ask is not None,
                        "depth_available": outcome.depth is not None,
                    }
                    for outcome in book_outcomes
                ],
            }

    try:
        await discover_provider("polymarket", PolymarketAdapter(), POLYMARKET_TERMS)
        await discover_provider("kalshi", KalshiAdapter(), KALSHI_TERMS)
    finally:
        if owned_client is not None:
            await owned_client.aclose()

    comparison = compare_candidates(candidates["polymarket"], candidates["kalshi"])
    return {
        "report_type": "G1 bounded public-market candidate discovery",
        "generated_at": _utc_now(),
        "scope": {
            "providers": ["polymarket", "kalshi"],
            "candidate_limit_per_provider": candidates_per_provider,
            "max_attempts": ceiling,
            "attempts_consumed": calls,
            "odds_api_calls": 0,
        },
        "request_evidence": requests,
        "candidate_counts": {provider: len(rows) for provider, rows in candidates.items()},
        "candidates": candidates,
        "candidate_overlap": comparison,
        "third_provider_candidate": {
            "provider": "the-odds-api",
            "evidence_report": "g1-probe-report-20261011T093506Z.json",
            "new_requests": 0,
            "credit_ceiling_for_referenced_measurement": 1,
            "comparability": "not established; event and settlement equivalence need human review",
        },
        "limitations": [
            "One selected outcome book per candidate was sampled; other Polymarket outcomes were not book-polled.",
            "Exact-title matches and lexical suggestions are review aids, not mapping or settlement decisions.",
            "One discovery window does not measure inter-update intervals or policy timing values.",
            "Response bodies are parsed in memory and are not included or persisted in this report.",
        ],
        "status": "measurement_only; no gate approvals",
    }


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Bounded Polymarket/Kalshi G1 candidate discovery")
    parser.add_argument(
        "--g1-discovery", action="store_true", help="select this manual discovery mode"
    )
    parser.add_argument("--execute", action="store_true", help="confirm public provider requests")
    parser.add_argument(
        "--max-attempts", type=int, required=True, help="hard request ceiling, max 12"
    )
    parser.add_argument(
        "--candidates", type=int, default=5, help="candidate limit per provider, max 5"
    )
    parser.add_argument("--report", type=Path, required=True, help="new redacted JSON report path")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if not args.g1_discovery:
        raise SystemExit("select --g1-discovery")
    if not args.execute:
        raise SystemExit("public provider calls refused; pass --execute explicitly")
    if args.report.exists():
        raise SystemExit("report destination already exists; choose a new timestamped path")
    report = asyncio.run(
        run_candidate_discovery(
            ceiling=args.max_attempts,
            candidates_per_provider=args.candidates,
        )
    )
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(
        json.dumps(
            {
                "report": str(args.report),
                "attempts_consumed": report["scope"]["attempts_consumed"],
                "ceiling": args.max_attempts,
                "candidate_counts": report["candidate_counts"],
            },
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
