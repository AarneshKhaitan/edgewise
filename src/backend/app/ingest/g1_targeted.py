"""Explicit, bounded discovery of one named event on Kalshi and Polymarket for settlement review.

The operator names both provider events; nothing is searched for or matched by title similarity.
Rate-change brackets are extracted by fixed rules and paired only as review candidates. This
module never creates a mapping and never asserts settlement equivalence. Response bodies are parsed
in memory and are not written; the report holds allow-listed metadata only.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import httpx

from app.ingest.g1_discovery import _status_outcome
from app.ingest.g1_probe import (
    KALSHI_TERMS,
    POLYMARKET_TERMS,
    _json,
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

TARGETED_HARD_CEILING = 12
TARGETED_MAX_BOOKS_PER_VENUE = 5
_KALSHI_EVENT = re.compile(r"[A-Z0-9][A-Z0-9-]{2,63}")
_POLYMARKET_EVENT = re.compile(r"[0-9]{1,12}")
# Settlement review needs complete rules text; the shared discovery cap cut clauses mid-sentence.
SETTLEMENT_TEXT_LIMIT = 8000
# Kalshi multivariate (combo/parlay) products; never comparable to a single-leg market.
_KALSHI_MULTIVARIATE_PREFIX = "KXMVE"


@dataclass(frozen=True)
class Bracket:
    """A Fed target-rate change bracket in basis points, as stated by the provider label."""

    direction: str  # "cut" | "hold" | "hike"
    bps: int
    bound: str  # "exactly" | "more_than" | "at_least"

    def as_dict(self) -> dict[str, Any]:
        return {"direction": self.direction, "bps": self.bps, "bound": self.bound}


def _settlement_text(*values: Any) -> list[str]:
    return _text(*values, limit=SETTLEMENT_TEXT_LIMIT)


def parse_rate_bracket(label: str) -> Bracket | None:
    """Extract a bracket from explicit wording only; unknown wording returns None for review."""
    text = " ".join(label.casefold().split())
    if re.search(r"\b(no change|maintains?|hold|unchanged)\b", text):
        return Bracket("hold", 0, "exactly")
    if re.search(r"\b(cut|decrease|lower)\b", text):
        direction = "cut"
    elif re.search(r"\b(hike|increase|raise)\b", text):
        direction = "hike"
    else:
        return None
    more_than = re.search(r"(?:>|more than )\s*(\d+)\s*(?:bps|bp)\b", text)
    if more_than:
        return Bracket(direction, int(more_than.group(1)), "more_than")
    at_least = re.search(r"(\d+)\s*\+\s*(?:bps|bp)\b|(\d+)\s*(?:bps|bp) or more\b", text)
    if at_least:
        return Bracket(direction, int(at_least.group(1) or at_least.group(2)), "at_least")
    exact = re.search(r"(\d+)\s*(?:bps|bp)\b", text)
    if exact:
        return Bracket(direction, int(exact.group(1)), "exactly")
    return None


def pair_brackets(
    kalshi: list[dict[str, Any]], polymarket: list[dict[str, Any]]
) -> dict[str, list[dict[str, Any]]]:
    """Classify every cross-venue market pair for human settlement review; never map."""
    exact, possible, rejected = [], [], []
    for ks in kalshi:
        for pm in polymarket:
            row = {
                "kalshi_market_id": ks["provider_market_id"],
                "kalshi_label": ks["bracket_label"],
                "polymarket_market_id": pm["provider_market_id"],
                "polymarket_label": pm["bracket_label"],
                "automatic_mapping": False,
                "settlement_equivalence": "not_asserted",
            }
            a, b = ks["parsed_bracket"], pm["parsed_bracket"]
            if a is None or b is None:
                possible.append({**row, "basis": "bracket wording not rule-parseable on one side"})
            elif a == b:
                exact.append({**row, "basis": "identical rule-parsed bracket"})
            elif (
                a["direction"] == b["direction"]
                and {a["bound"], b["bound"]} == {"more_than", "at_least"}
                and (b if b["bound"] == "at_least" else a)["bps"]
                == (a if a["bound"] == "more_than" else b)["bps"] + 25
            ):
                possible.append(
                    {
                        **row,
                        "basis": "'more than N' vs 'at least N+25' coincide only on a 25 bp "
                        "grid; off-grid rounding rules must be reviewed",
                    }
                )
            else:
                rejected.append({**row, "basis": "different rule-parsed bracket"})
    return {
        "exact_bracket_candidates": exact,
        "possible_candidates_needing_review": possible,
        "rejected_pairs": rejected,
    }


def _kalshi_market(row: dict[str, Any]) -> dict[str, Any]:
    label = str(row.get("yes_sub_title") or row.get("subtitle") or row.get("title") or "")
    bracket = parse_rate_bracket(label)
    return {
        "provider_market_id": str(row.get("ticker") or ""),
        "provider_event_id": str(row.get("event_ticker") or ""),
        "title": str(row.get("title") or "")[:500],
        "bracket_label": label[:200],
        "parsed_bracket": bracket.as_dict() if bracket else None,
        "outcome_labels": ["YES", "NO"],
        "status": row.get("status"),
        "settlement_wording": _settlement_text(
            row.get("rules_primary"), row.get("rules_secondary")
        ),
        "source_timestamps": {
            key: str(row[key])
            for key in ("updated_time", "open_time", "close_time", "expected_expiration_time")
            if row.get(key)
        },
        "discovery_quote": {
            key: row.get(key)
            for key in ("yes_bid_dollars", "yes_ask_dollars", "yes_bid_size_fp", "yes_ask_size_fp")
            if isinstance(row.get(key), (str, int, float))
        },
        "orderbook_sample": None,
    }


def _polymarket_market(row: dict[str, Any]) -> dict[str, Any]:
    label = str(row.get("groupItemTitle") or row.get("question") or "")
    bracket = parse_rate_bracket(label)
    outcomes = row.get("outcomes")
    tokens = row.get("clobTokenIds")
    try:
        outcomes = json.loads(outcomes) if isinstance(outcomes, str) else outcomes
        tokens = json.loads(tokens) if isinstance(tokens, str) else tokens
    except json.JSONDecodeError:
        outcomes, tokens = None, None
    aligned = (
        isinstance(outcomes, list) and isinstance(tokens, list) and len(outcomes) == len(tokens)
    )
    return {
        "provider_market_id": str(row.get("conditionId") or ""),
        "title": str(row.get("question") or "")[:500],
        "bracket_label": label[:200],
        "parsed_bracket": bracket.as_dict() if bracket else None,
        "outcome_labels": [str(item) for item in outcomes] if aligned else [],
        "outcome_token_ids": [str(item) for item in tokens] if aligned else [],
        "status": {"active": row.get("active"), "closed": row.get("closed")},
        "settlement_wording": _settlement_text(row.get("description"), row.get("resolutionSource")),
        "source_timestamps": {
            key: str(row[key]) for key in ("updatedAt", "startDate", "endDate") if row.get(key)
        },
        "discovery_quote": {
            key: row.get(key)
            for key in ("bestBid", "bestAsk", "lastTradePrice")
            if isinstance(row.get(key), (str, int, float))
        },
        "orderbook_sample": None,
    }


async def run_targeted_discovery(
    *,
    kalshi_event: str,
    polymarket_event_id: str,
    ceiling: int,
    books_per_venue: int,
    sender=None,
) -> dict[str, Any]:
    """Read two named events and at most ``books_per_venue`` order books on each venue."""
    if not _KALSHI_EVENT.fullmatch(kalshi_event):
        raise ValueError("Kalshi event ticker is not a plain public identifier")
    if kalshi_event.startswith(_KALSHI_MULTIVARIATE_PREFIX):
        raise ValueError("Kalshi multivariate (combo) events are excluded from comparison")
    if not _POLYMARKET_EVENT.fullmatch(polymarket_event_id):
        raise ValueError("Polymarket event id must be numeric")
    if not 0 <= books_per_venue <= TARGETED_MAX_BOOKS_PER_VENUE:
        raise ValueError(f"books per venue must be between 0 and {TARGETED_MAX_BOOKS_PER_VENUE}")
    if not 2 + 2 * books_per_venue <= ceiling <= TARGETED_HARD_CEILING:
        raise ValueError(
            f"attempt ceiling must cover two event reads plus selected books "
            f"and be at most {TARGETED_HARD_CEILING}"
        )

    owned_client = None
    if sender is None:
        owned_client = httpx.AsyncClient(verify=True, follow_redirects=False, trust_env=True)
        sender = owned_client
    transport = AsyncHttpTransport(sender)
    requests: list[dict[str, Any]] = []
    kalshi_adapter, polymarket_adapter = KalshiAdapter(), PolymarketAdapter()

    async def call(provider, terms, request, *, purpose, endpoint, identifier, adapter=None):
        if len(requests) >= ceiling:
            return None, None, ()
        entry = {
            "attempt": len(requests) + 1,
            "provider": provider,
            "purpose": purpose,
            "official_source": terms,
            "access_mode": "public unauthenticated GET",
            "endpoint": endpoint,
            "public_identifier": identifier,
            "requested_at": _utc_now(),
        }
        requests.append(entry)
        try:
            result = await transport.send(request)
        except TransportError as exc:
            entry.update(
                response_at=_utc_now(),
                latency_ms=None,
                status=None,
                headers={},
                outcome="transport_error",
                error_category=exc.category,
            )
            return None, None, ()
        response = result.response
        document = _json(response.body)
        parsed, parser_error = (), None
        if adapter is not None and 200 <= response.status < 300:
            try:
                parsed = adapter.parse_response(request, response)
            except EmptyOrderBook:
                parser_error = "empty_order_book"
            except (AdapterError, ValueError):
                parser_error = "malformed_response"
        if adapter is None and 200 <= response.status < 300 and not isinstance(document, dict):
            parser_error = "malformed_response"
        outcome, error_category = _status_outcome(response.status, parser_error)
        entry.update(
            response_at=response.received_at.isoformat(timespec="milliseconds").replace(
                "+00:00", "Z"
            ),
            latency_ms=result.latency_ms,
            status=response.status,
            headers=_safe_probe_headers(provider, dict(response.headers)),
            outcome=outcome,
            error_category=error_category,
            data_shape=_shape(document) if 200 <= response.status < 300 else None,
        )
        return response, document, parsed

    def book_sample(response, parsed, sampled_outcome) -> dict[str, Any]:
        market = parsed[0] if parsed else None
        return {
            "sampled_outcome": sampled_outcome,
            "status": response.status if response else None,
            "outcome": requests[-1]["outcome"],
            "provider_timestamp": (
                market.provider_ts.isoformat().replace("+00:00", "Z")
                if market and market.provider_ts
                else None
            ),
            "quotes": [
                {
                    "outcome_name": item.name,
                    "price": item.price,
                    "bid": item.bid,
                    "ask": item.ask,
                    "last": item.last,
                    "depth": item.depth,
                }
                for item in (market.outcomes if market else ())
            ],
        }

    kalshi_event_meta: dict[str, Any] = {}
    polymarket_event_meta: dict[str, Any] = {}
    kalshi_markets: list[dict[str, Any]] = []
    polymarket_markets: list[dict[str, Any]] = []
    excluded: list[dict[str, Any]] = []
    try:
        base = kalshi_adapter.base_url
        _, document, _ = await call(
            "kalshi",
            KALSHI_TERMS,
            RequestSpec(
                "kalshi-event",
                "discovery",
                "GET",
                f"{base}/events/{kalshi_event}",
                {"Accept": "application/json"},
                {"with_nested_markets": "true"},
            ),
            purpose="event_discovery",
            endpoint="https://external-api.kalshi.com/trade-api/v2/events/{event_ticker}",
            identifier=kalshi_event,
        )
        event = document.get("event") if isinstance(document, dict) else None
        if isinstance(event, dict):
            kalshi_event_meta = {
                "event_ticker": event.get("event_ticker"),
                "series_ticker": event.get("series_ticker"),
                "title": event.get("title"),
                "sub_title": event.get("sub_title"),
                "category": event.get("category"),
                "strike_date": event.get("strike_date"),
                "mutually_exclusive": event.get("mutually_exclusive"),
                "settlement_sources": [
                    {"name": source.get("name"), "url": source.get("url")}
                    for source in event.get("settlement_sources") or []
                    if isinstance(source, dict)
                ],
            }
            rows = event.get("markets") or document.get("markets") or []
            for row in rows if isinstance(rows, list) else []:
                if not isinstance(row, dict) or not row.get("ticker"):
                    continue
                ticker = str(row["ticker"])
                if ticker.startswith(_KALSHI_MULTIVARIATE_PREFIX) or row.get(
                    "mve_collection_ticker"
                ):
                    excluded.append({"provider": "kalshi", "id": ticker, "reason": "multivariate"})
                    continue
                kalshi_markets.append(_kalshi_market(row))

        _, document, _ = await call(
            "polymarket",
            POLYMARKET_TERMS,
            RequestSpec(
                "polymarket-event",
                "discovery",
                "GET",
                f"https://gamma-api.polymarket.com/events/{polymarket_event_id}",
                {"Accept": "application/json"},
                {},
            ),
            purpose="event_discovery",
            endpoint="https://gamma-api.polymarket.com/events/{event_id}",
            identifier=polymarket_event_id,
        )
        if isinstance(document, dict):
            polymarket_event_meta = {
                "event_id": document.get("id"),
                "slug": document.get("slug"),
                "title": document.get("title"),
                "end_date": document.get("endDate"),
                "neg_risk": document.get("negRisk"),
                "settlement_wording": _settlement_text(
                    document.get("description"), document.get("resolutionSource")
                ),
                "tags": sorted(
                    str(tag.get("slug"))
                    for tag in document.get("tags") or []
                    if isinstance(tag, dict) and tag.get("slug")
                ),
            }
            for row in document.get("markets") or []:
                if isinstance(row, dict) and row.get("conditionId"):
                    polymarket_markets.append(_polymarket_market(row))

        for market in kalshi_markets[:books_per_venue]:
            request = kalshi_adapter.request_plan(
                AdapterContext("", "", market["provider_market_id"])
            )[0]
            response, _, parsed = await call(
                "kalshi",
                KALSHI_TERMS,
                request,
                purpose="orderbook_sample",
                endpoint="https://external-api.kalshi.com/trade-api/v2/markets/{ticker}/orderbook",
                identifier=market["provider_market_id"],
                adapter=kalshi_adapter,
            )
            market["orderbook_sample"] = book_sample(response, parsed, "YES/NO")

        for market in polymarket_markets[:books_per_venue]:
            labels, tokens = market["outcome_labels"], market["outcome_token_ids"]
            if "Yes" not in labels:
                continue
            token = tokens[labels.index("Yes")]
            request = replace(
                polymarket_adapter.request_plan(AdapterContext("", "", token))[0],
                context={"outcome_name": "Yes"},
            )
            response, _, parsed = await call(
                "polymarket",
                POLYMARKET_TERMS,
                request,
                purpose="orderbook_sample",
                endpoint="https://clob.polymarket.com/book",
                identifier=token,
                adapter=polymarket_adapter,
            )
            market["orderbook_sample"] = book_sample(response, parsed, "Yes")
    finally:
        if owned_client is not None:
            await owned_client.aclose()

    return {
        "report_type": "G1 bounded targeted event discovery",
        "generated_at": _utc_now(),
        "scope": {
            "providers": ["kalshi", "polymarket"],
            "kalshi_event": kalshi_event,
            "polymarket_event_id": polymarket_event_id,
            "max_attempts": ceiling,
            "books_per_venue": books_per_venue,
            "attempts_consumed": len(requests),
            "odds_api_calls": 0,
        },
        "request_evidence": requests,
        "events": {"kalshi": kalshi_event_meta, "polymarket": polymarket_event_meta},
        "market_counts": {"kalshi": len(kalshi_markets), "polymarket": len(polymarket_markets)},
        "markets": {"kalshi": kalshi_markets, "polymarket": polymarket_markets},
        "excluded_markets": excluded,
        "candidate_pairs": pair_brackets(kalshi_markets, polymarket_markets),
        "limitations": [
            "Brackets are extracted by fixed wording rules; pairs are review candidates only.",
            "Settlement equivalence, timing basis and rounding rules require human review.",
            "One window does not measure inter-update intervals or policy timing values.",
            "Polymarket books were sampled for the Yes token only.",
            "Response bodies are parsed in memory and are not included or persisted.",
        ],
        "status": "measurement_only; no mapping, no gate approvals",
    }


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Bounded targeted Kalshi/Polymarket discovery")
    parser.add_argument("--g1-targeted", action="store_true", help="select this manual mode")
    parser.add_argument("--execute", action="store_true", help="confirm public provider requests")
    parser.add_argument("--kalshi-event", required=True, help="named Kalshi event ticker")
    parser.add_argument("--polymarket-event-id", required=True, help="named Polymarket event id")
    parser.add_argument(
        "--max-attempts", type=int, required=True, help="hard request ceiling, max 12"
    )
    parser.add_argument("--books", type=int, default=5, help="order books per venue, max 5")
    parser.add_argument("--report", type=Path, required=True, help="new redacted JSON report path")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if not args.g1_targeted:
        raise SystemExit("select --g1-targeted")
    if not args.execute:
        raise SystemExit("public provider calls refused; pass --execute explicitly")
    if args.report.exists():
        raise SystemExit("report destination already exists; choose a new timestamped path")
    report = asyncio.run(
        run_targeted_discovery(
            kalshi_event=args.kalshi_event,
            polymarket_event_id=args.polymarket_event_id,
            ceiling=args.max_attempts,
            books_per_venue=args.books,
        )
    )
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    pairs = report["candidate_pairs"]
    print(
        json.dumps(
            {
                "report": str(args.report),
                "attempts_consumed": report["scope"]["attempts_consumed"],
                "ceiling": args.max_attempts,
                "market_counts": report["market_counts"],
                "pair_counts": {key: len(value) for key, value in pairs.items()},
            },
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
