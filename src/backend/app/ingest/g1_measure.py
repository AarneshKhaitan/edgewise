"""Explicit, bounded G1 cadence measurement over the approved FOMC instruments (B11).

Each cycle makes exactly one Polymarket POST /books read (every approved market's Yes and No
books) and one Kalshi order-book read for one approved ticker. The total is capped at 120 public
requests. Response bodies are parsed in memory; the report keeps redacted metrics only.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import stat
import statistics
import sys
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from itertools import pairwise
from pathlib import Path
from typing import Any

import httpx

from app.core.config import load_settings
from app.ingest.controlled_mapping import load_controlled_mapping
from app.ingest.g1_discovery import _status_outcome
from app.ingest.g1_probe import KALSHI_TERMS, POLYMARKET_TERMS, _json, _utc_now
from app.ingest.http_transport import AsyncHttpTransport
from app.ingest.protocol import AdapterContext, AdapterError, EmptyOrderBook, TransportError
from app.ingest.providers import KalshiAdapter, PolymarketAdapter

MEASURE_MAX_REQUESTS = 120
MEASURE_MAX_CYCLES = 60
MEASURE_MIN_INTERVAL_SECONDS = 30
RATE_LIMIT_HEADERS = (
    "retry-after",
    "x-ratelimit-limit",
    "x-ratelimit-remaining",
    "x-ratelimit-reset",
)
CONSECUTIVE_FAILURE_STOP = 3


def _content_hash(value: Any) -> str:
    """Hash of the order-book levels only, for change detection; the levels are not stored."""
    canonical = json.dumps(value, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


def _rate_limit_headers(headers: dict[str, str]) -> dict[str, str]:
    lowered = {key.lower(): value for key, value in headers.items()}
    return {
        name: lowered[name]
        if lowered.get(name, "").isdigit() and len(lowered[name]) <= 12
        else "not_offered"
        for name in RATE_LIMIT_HEADERS
    }


def _quote_availability(markets) -> dict[str, Any]:
    outcomes = [outcome for market in markets for outcome in market.outcomes]
    return {
        "markets": len(markets),
        "complete_binary_markets": sum(len(market.outcomes) == 2 for market in markets),
        "outcomes_quoted": len(outcomes),
        "bid": sum(o.bid is not None for o in outcomes),
        "ask": sum(o.ask is not None for o in outcomes),
        "last": sum(o.last is not None for o in outcomes),
        "depth": sum(o.depth is not None for o in outcomes),
    }


def _percentiles(values: list[float]) -> dict[str, Any]:
    if not values:
        return {"n": 0}
    ordered = sorted(values)

    def pick(q: float) -> float:
        return ordered[min(len(ordered) - 1, max(0, round(q * (len(ordered) - 1))))]

    return {
        "n": len(ordered),
        "min": ordered[0],
        "p50": pick(0.50),
        "p90": pick(0.90),
        "p95": pick(0.95),
        "max": ordered[-1],
        "mean": round(statistics.fmean(ordered), 3),
    }


def _change_intervals(observations: list[tuple[datetime, str]]) -> list[float]:
    """Seconds between successive observed content changes (first observation is a baseline)."""
    changes = [
        stamp
        for index, (stamp, digest) in enumerate(observations)
        if index > 0 and digest != observations[index - 1][1]
    ]
    return [(b - a).total_seconds() for a, b in pairwise(changes)]


async def run_measurement(
    *,
    mapping_path: str | Path,
    kalshi_ticker: str,
    cycles: int,
    interval_seconds: float,
    sender=None,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> dict[str, Any]:
    if not 1 <= cycles <= MEASURE_MAX_CYCLES or cycles * 2 > MEASURE_MAX_REQUESTS:
        raise ValueError(
            f"cycles must be between 1 and {MEASURE_MAX_CYCLES} (≤{MEASURE_MAX_REQUESTS} requests)"
        )
    if interval_seconds < MEASURE_MIN_INTERVAL_SECONDS and sender is None:
        raise ValueError(
            f"live measurement cycles must be at least {MEASURE_MIN_INTERVAL_SECONDS} s apart"
        )
    mapping = load_controlled_mapping(mapping_path)
    if (kalshi_ticker,) not in mapping.instruments("kalshi"):
        raise ValueError("Kalshi ticker is not an approved mapped market")
    pm_adapter, kalshi_adapter = PolymarketAdapter(), KalshiAdapter()
    pm_request = pm_adapter.request_plan(
        AdapterContext("", "", instruments=mapping.instruments("polymarket"))
    )[0]
    kalshi_request = kalshi_adapter.request_plan(
        AdapterContext("", "", instruments=((kalshi_ticker,),))
    )[0]

    owned = None
    if sender is None:
        owned = httpx.AsyncClient(verify=True, follow_redirects=False, trust_env=True)
        sender = owned
    transport = AsyncHttpTransport(sender)
    requests: list[dict[str, Any]] = []
    history: dict[str, list[tuple[datetime, str]]] = {}
    provider_hash_history: dict[str, list[tuple[datetime, str]]] = {}
    lags: list[float] = []
    stop_reason = None
    consecutive_failures = {"polymarket": 0, "kalshi": 0}

    async def measure(provider, adapter, request, terms, cycle):
        nonlocal stop_reason
        entry: dict[str, Any] = {
            "cycle": cycle,
            "provider": provider,
            "endpoint": "https://clob.polymarket.com/books"
            if provider == "polymarket"
            else "https://external-api.kalshi.com/trade-api/v2/markets/{ticker}/orderbook",
            "official_source": terms,
            "requested_at": _utc_now(),
        }
        requests.append(entry)
        try:
            result = await transport.send(request)
        except TransportError as exc:
            entry.update(
                status=None,
                latency_ms=None,
                outcome="transport_error",
                error_category=exc.category,
                rate_limit_headers="no_response",
            )
            consecutive_failures[provider] += 1
            return
        response = result.response
        received = response.received_at
        entry.update(
            status=response.status,
            latency_ms=result.latency_ms,
            received_at=received.isoformat(timespec="milliseconds").replace("+00:00", "Z"),
            rate_limit_headers=_rate_limit_headers(dict(response.headers)),
        )
        markets, parser_error = (), None
        if 200 <= response.status < 300:
            try:
                markets = adapter.parse_response(request, response)
            except EmptyOrderBook:
                parser_error = "empty_order_book"
            except (AdapterError, ValueError):
                parser_error = "malformed_response"
        outcome, error_category = _status_outcome(response.status, parser_error)
        entry.update(outcome=outcome, error_category=error_category)
        if outcome == "http_429":
            stop_reason = "provider returned HTTP 429; stopped to respect its limit"
        consecutive_failures[provider] = (
            0 if outcome in {"http_ok", "empty_order_book"} else consecutive_failures[provider] + 1
        )
        if outcome != "http_ok":
            return
        entry["quote_availability"] = _quote_availability(markets)
        document = _json(response.body)
        if provider == "polymarket":
            stamps = {}
            for book in document:
                key = f"polymarket:{book['asset_id'][:12]}"
                history.setdefault(key, []).append(
                    (received, _content_hash([book.get("bids"), book.get("asks")]))
                )
                if book.get("hash"):
                    provider_hash_history.setdefault(key, []).append((received, str(book["hash"])))
                stamp = book.get("timestamp")
                if isinstance(stamp, str) and stamp.isdigit():
                    stamps[key] = datetime.fromtimestamp(int(stamp) / 1000, UTC)
            entry["provider_timestamps"] = {
                k: v.isoformat(timespec="milliseconds").replace("+00:00", "Z")
                for k, v in stamps.items()
            }
            lags.extend((received - stamp).total_seconds() for stamp in stamps.values())
        else:
            book = document.get("orderbook_fp") or {}
            key = f"kalshi:{kalshi_ticker}"
            history.setdefault(key, []).append(
                (received, _content_hash([book.get("yes_dollars"), book.get("no_dollars")]))
            )
            entry["provider_timestamps"] = "not_offered"

    try:
        for cycle in range(1, cycles + 1):
            if cycle > 1:
                await sleep(interval_seconds)
            await measure("polymarket", pm_adapter, pm_request, POLYMARKET_TERMS, cycle)
            await measure("kalshi", kalshi_adapter, kalshi_request, KALSHI_TERMS, cycle)
            if (
                stop_reason is None
                and max(consecutive_failures.values()) >= CONSECUTIVE_FAILURE_STOP
            ):
                stop_reason = (
                    f"{CONSECUTIVE_FAILURE_STOP} consecutive failed requests for one provider"
                )
            if stop_reason:
                break
    finally:
        if owned is not None:
            await owned.aclose()

    def provider_summary(provider: str) -> dict[str, Any]:
        rows = [row for row in requests if row["provider"] == provider]
        offered = {
            name: sorted(
                {
                    row["rate_limit_headers"][name]
                    for row in rows
                    if isinstance(row.get("rate_limit_headers"), dict)
                }
            )
            for name in RATE_LIMIT_HEADERS
        }
        return {
            "requests": len(rows),
            "outcomes": {
                o: sum(r.get("outcome") == o for r in rows)
                for o in sorted({r.get("outcome") for r in rows})
            },
            "latency_ms": _percentiles(
                [r["latency_ms"] for r in rows if r.get("latency_ms") is not None]
            ),
            "empty_book_responses": sum(r.get("outcome") == "empty_order_book" for r in rows),
            "incomplete_market_observations": sum(
                r["quote_availability"]["markets"]
                - r["quote_availability"]["complete_binary_markets"]
                for r in rows
                if "quote_availability" in r
            ),
            "rate_limit_headers": offered,
        }

    received_by_provider = {
        provider: [
            datetime.fromisoformat(r["received_at"])
            for r in requests
            if r["provider"] == provider and r.get("outcome") == "http_ok"
        ]
        for provider in ("polymarket", "kalshi")
    }
    return {
        "report_type": "G1 bounded cadence measurement (B11)",
        "generated_at": _utc_now(),
        "status": "measurement_only",
        "scope": {
            "mapping_artefact": str(Path(mapping_path).as_posix()),
            "mapping_version": mapping.mapping_version,
            "mapping_sha256": mapping.sha256,
            "polymarket_markets": [item[0] for item in mapping.instruments("polymarket")],
            "kalshi_ticker": kalshi_ticker,
            "cycles_planned": cycles,
            "cycles_run": max((row["cycle"] for row in requests), default=0),
            "interval_seconds": interval_seconds,
            "max_requests": MEASURE_MAX_REQUESTS,
            "requests_made": len(requests),
            "odds_api_calls": 0,
            "tls_verification": "enabled",
            "stop_reason": stop_reason,
        },
        "providers": {p: provider_summary(p) for p in ("polymarket", "kalshi")},
        "successful_poll_gaps_seconds": {
            p: _percentiles([(b - a).total_seconds() for a, b in pairwise(v)])
            for p, v in received_by_provider.items()
        },
        "content_change": {
            key: {
                "observations": len(obs),
                "changes": sum(obs[i][1] != obs[i - 1][1] for i in range(1, len(obs))),
                "intervals_between_changes_seconds": _percentiles(_change_intervals(obs)),
            }
            for key, obs in sorted(history.items())
        },
        "provider_hash_change": {
            key: {
                "observations": len(obs),
                "changes": sum(obs[i][1] != obs[i - 1][1] for i in range(1, len(obs))),
            }
            for key, obs in sorted(provider_hash_history.items())
        },
        "polymarket_provider_timestamp_age_seconds": _percentiles([round(v, 3) for v in lags]),
        "requests": requests,
        "limitations": [
            "Content changes are detected only at the polling interval; faster changes are not observable.",
            "Kalshi order books carry no provider timestamp; Kalshi freshness can use receipt time only.",
            "Absent rate-limit headers are recorded as not_offered; no quota fact is inferred.",
            "Order-book levels are hashed in memory; no response body is written.",
        ],
    }


def write_immutable_report(path: Path, report: dict[str, Any]) -> str:
    if path.exists():
        raise SystemExit("report destination already exists; choose a new timestamped path")
    path.parent.mkdir(parents=True, exist_ok=True)
    data = (json.dumps(report, indent=2, sort_keys=True) + "\n").encode("utf-8")
    with open(path, "xb") as handle:
        handle.write(data)
    os.chmod(path, stat.S_IREAD | stat.S_IRGRP | stat.S_IROTH)
    return hashlib.sha256(data).hexdigest()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Bounded G1 FOMC cadence measurement")
    parser.add_argument("--g1-measure", action="store_true")
    parser.add_argument("--execute", action="store_true", help="confirm public provider requests")
    parser.add_argument("--mapping", required=True, help="approved mapping artefact")
    parser.add_argument("--kalshi-ticker", required=True)
    parser.add_argument("--cycles", type=int, default=MEASURE_MAX_CYCLES)
    parser.add_argument("--interval", type=float, default=MEASURE_MIN_INTERVAL_SECONDS)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args(argv)
    if not args.g1_measure:
        raise SystemExit("select --g1-measure")
    if not args.execute:
        raise SystemExit("public provider calls refused; pass --execute explicitly")
    if args.report.exists():
        raise SystemExit("report destination already exists; choose a new timestamped path")
    settings = load_settings()  # the ignored local .env; no credential is read for public venues
    if settings.environment != "development":
        raise SystemExit("G1 measurement is restricted to development")
    report = asyncio.run(
        run_measurement(
            mapping_path=args.mapping,
            kalshi_ticker=args.kalshi_ticker,
            cycles=args.cycles,
            interval_seconds=args.interval,
        )
    )
    digest = write_immutable_report(args.report, report)
    print(
        json.dumps(
            {
                "report": str(args.report),
                "sha256": digest,
                "requests_made": report["scope"]["requests_made"],
                "cycles_run": report["scope"]["cycles_run"],
                "stop_reason": report["scope"]["stop_reason"],
            }
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
