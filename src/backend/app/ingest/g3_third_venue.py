"""Bounded, opt-in third-venue spike for the FOMC Oct 2026 scope (WAVE-03-ACCEPTANCE §5, V-1).

At most four public, unauthenticated GETs to a fixed host allowlist (PredictIt market data,
Manifold search). The client identifies itself honestly and does not retry or disguise itself: a
refusal is recorded as a refusal. Response bodies are parsed in memory; only allow-listed
metadata is written. No mapping, settlement equivalence or approval is asserted — candidates are
listed for human review.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from app.ingest.g1_targeted import parse_rate_bracket

MAX_REQUESTS = 4
USER_AGENT = "EDGEWISE-academic-research/0.1 (NTU SC3040 coursework; non-trading, public data)"
VENUES = {
    "predictit": {
        "url": "https://www.predictit.org/api/marketdata/all/",
        "params": {},
        "terms": "https://www.predictit.org/terms-and-conditions (not readable by automated fetch: HTTP 403)",
        "money": "real money (US-regulated venue)",
    },
    "manifold": {
        "url": "https://api.manifold.markets/v0/search-markets",
        "params": {"term": "fed october 2026", "filter": "open", "limit": "50"},
        "terms": "https://docs.manifold.markets/api (public reads; academic/non-commercial use permitted)",
        "money": "play money (mana) unless token = CASH",
    },
}
HOSTS = {"www.predictit.org", "api.manifold.markets"}
RATE_HEADERS = ("retry-after", "x-ratelimit-limit", "x-ratelimit-remaining", "x-ratelimit-reset")
FOMC = re.compile(r"\b(fed|fomc|federal reserve|interest rate)", re.IGNORECASE)
OCTOBER_2026 = re.compile(r"\boct(ober)?\b.*2026|2026.*\boct(ober)?\b", re.IGNORECASE)


def _bracket(text: str) -> dict[str, Any] | None:
    bracket = parse_rate_bracket(text)
    return bracket.as_dict() if bracket else None


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _predictit(document: Any) -> list[dict[str, Any]]:
    markets = document.get("markets") if isinstance(document, dict) else None
    found = []
    for market in markets or []:
        name = str(market.get("name") or "")
        if not FOMC.search(name):
            continue
        contracts = [
            {
                "contract_id": c.get("id"),
                "label": c.get("name") or c.get("shortName"),
                "parsed_bracket": _bracket(str(c.get("name") or c.get("shortName") or "")),
                "status": c.get("status"),
                "last_trade_price": c.get("lastTradePrice"),
                "best_buy_yes": c.get("bestBuyYesCost"),
                "best_sell_yes": c.get("bestSellYesCost"),
                "date_end": c.get("dateEnd"),
            }
            for c in market.get("contracts") or []
            if isinstance(c, dict)
        ]
        found.append(
            {
                "market_id": market.get("id"),
                "name": name[:300],
                "status": market.get("status"),
                "timestamp": market.get("timeStamp"),
                "mentions_october_2026": bool(OCTOBER_2026.search(name)),
                "contracts": contracts,
            }
        )
    return found


def _manifold(document: Any) -> list[dict[str, Any]]:
    found = []
    for market in document if isinstance(document, list) else []:
        question = str(market.get("question") or "")
        if not FOMC.search(question):
            continue
        found.append(
            {
                "market_id": market.get("id"),
                "question": question[:300],
                "outcome_type": market.get("outcomeType"),
                "token": market.get("token"),
                "probability": market.get("probability"),
                "close_time": market.get("closeTime"),
                "is_resolved": market.get("isResolved"),
                "mentions_october_2026": bool(OCTOBER_2026.search(question)),
                "parsed_bracket": _bracket(question),
                "volume": market.get("volume"),
            }
        )
    return found


PARSERS = {"predictit": _predictit, "manifold": _manifold}


def run_spike(*, sender=None) -> dict[str, Any]:
    owned = None
    if sender is None:
        owned = httpx.Client(verify=True, follow_redirects=False, trust_env=True, timeout=10)
        sender = owned
    requests: list[dict[str, Any]] = []
    candidates: dict[str, Any] = {}
    try:
        for venue, spec in VENUES.items():
            if len(requests) >= MAX_REQUESTS:
                break
            if httpx.URL(spec["url"]).host not in HOSTS:
                raise ValueError("venue host is not on the spike allowlist")
            entry: dict[str, Any] = {
                "venue": venue,
                "endpoint": spec["url"],
                "requested_at": _now(),
            }
            requests.append(entry)
            started = time.perf_counter()
            try:
                response = sender.get(
                    spec["url"],
                    params=spec["params"],
                    headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
                )
            except httpx.HTTPError as exc:
                entry.update(status=None, outcome="transport_error", error_class=type(exc).__name__)
                candidates[venue] = None
                continue
            entry.update(
                status=response.status_code,
                latency_ms=round((time.perf_counter() - started) * 1000),
                received_at=_now(),
                rate_limit_headers={
                    name: response.headers.get(name, "not_offered") for name in RATE_HEADERS
                },
            )
            if response.status_code != 200:
                entry["outcome"] = "refused" if response.status_code in (401, 403) else "http_error"
                candidates[venue] = None
                continue
            try:
                document = response.json()
            except ValueError:
                entry["outcome"] = "malformed_response"
                candidates[venue] = None
                continue
            entry["outcome"] = "http_ok"
            candidates[venue] = PARSERS[venue](document)
    finally:
        if owned is not None:
            owned.close()
    return {
        "report_type": "Wave 3 bounded third-venue spike (V-1)",
        "generated_at": _now(),
        "status": "measurement only; no mapping, no settlement equivalence, no approval",
        "scope": "FOMC rate decision announced 28 Oct 2026; exact brackets hold / cut 25 / hike 25",
        "max_requests": MAX_REQUESTS,
        "requests_made": len(requests),
        "odds_api_calls": 0,
        "user_agent": USER_AGENT,
        "venues": {v: {"terms": s["terms"], "money": s["money"]} for v, s in VENUES.items()},
        "request_evidence": requests,
        "fomc_candidates": candidates,
        "limitations": [
            "One read per venue; no order books, no inter-update intervals, no settlement rules text.",
            "A listed candidate is a lead for human review, not a comparable venue.",
            "Response bodies were parsed in memory and are not stored.",
        ],
    }


def market_detail(market_id: str, *, sender=None) -> dict[str, Any]:
    """One bounded read of a single Manifold market: its answers and its resolution wording."""
    if not re.fullmatch(r"[A-Za-z0-9]{6,32}", market_id):
        raise ValueError("market id must be a plain public identifier")
    owned = None
    if sender is None:
        owned = httpx.Client(verify=True, follow_redirects=False, trust_env=True, timeout=10)
        sender = owned
    url = f"https://api.manifold.markets/v0/market/{market_id}"
    entry: dict[str, Any] = {"venue": "manifold", "endpoint": url, "requested_at": _now()}
    try:
        started = time.perf_counter()
        response = sender.get(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
        entry.update(
            status=response.status_code,
            latency_ms=round((time.perf_counter() - started) * 1000),
            outcome="http_ok" if response.status_code == 200 else "http_error",
        )
        market = response.json() if response.status_code == 200 else {}
    finally:
        if owned is not None:
            owned.close()
    description = market.get("textDescription") or ""
    return {
        "request": entry,
        "market_id": market_id,
        "question": str(market.get("question") or "")[:300],
        "token": market.get("token"),
        "outcome_type": market.get("outcomeType"),
        "close_time": market.get("closeTime"),
        "resolution_wording": str(description)[:2000],
        "answers": [
            {
                "label": str(a.get("text") or "")[:120],
                "parsed_bracket": _bracket(str(a.get("text") or "")),
                "probability": a.get("probability"),
            }
            for a in market.get("answers") or []
            if isinstance(a, dict)
        ],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--g3-third-venue", action="store_true")
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--manifold-market", help="read one named Manifold market (1 request)")
    args = parser.parse_args(argv)
    if not args.g3_third_venue or not args.execute:
        raise SystemExit("public provider calls refused; pass --g3-third-venue --execute")
    if args.report.exists():
        raise SystemExit("report exists; choose a new timestamped path")
    if args.manifold_market:
        report = market_detail(args.manifold_market)
        args.report.write_text(
            json.dumps(report, indent=2, default=str) + "\n", encoding="utf-8", newline="\n"
        )
        print(json.dumps({"report": str(args.report), "status": report["request"].get("status")}))
        return 0
    report = run_spike()
    args.report.write_text(
        json.dumps(report, indent=2, default=str) + "\n", encoding="utf-8", newline="\n"
    )
    print(
        json.dumps(
            {
                "report": str(args.report),
                "requests_made": report["requests_made"],
                "outcomes": [r.get("outcome") for r in report["request_evidence"]],
            }
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
