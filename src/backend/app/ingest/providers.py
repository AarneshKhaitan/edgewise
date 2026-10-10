"""Read-only provider request plans and parsers.

The adapters are deliberately pure: they neither create a client nor persist parsed data.  The
caller retains the untouched response body before invoking ``parse_response``.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote

from app.ingest.protocol import (
    AdapterContext,
    AdapterError,
    ParsedMarket,
    ParsedOutcome,
    RawResponse,
    RequestSpec,
)


def _json(body: bytes) -> Any:
    try:
        return json.loads(body)
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise AdapterError("provider response was not valid JSON") from None


def _timestamp(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return result.replace(tzinfo=UTC) if result.tzinfo is None else result.astimezone(UTC)


def _spec(request_id: str, url: str, params: dict[str, str] | None = None) -> RequestSpec:
    return RequestSpec(
        request_id=request_id,
        kind="discovery",
        method="GET",
        url=url,
        headers={"Accept": "application/json", "Accept-Encoding": "identity"},
        params=params or {},
    )


class PolymarketAdapter:
    provider_slug = "polymarket"
    venue_slug = "polymarket"

    def request_plan(self, context: AdapterContext) -> tuple[RequestSpec, ...]:
        if context.event_id:
            token = quote(context.event_id, safe="")
            return (
                _spec("polymarket-book", "https://clob.polymarket.com/book", {"token_id": token}),
            )
        return (
            _spec(
                "polymarket-discovery",
                "https://gamma-api.polymarket.com/markets",
                {
                    "closed": "false",
                    "limit": "20",
                    "order": "updatedAt",
                    "ascending": "false",
                },
            ),
        )

    def parse_response(
        self, request: RequestSpec, response: RawResponse
    ) -> tuple[ParsedMarket, ...]:
        body = _json(response.body)
        if request.request_id == "polymarket-book":
            if (
                not isinstance(body, dict)
                or not isinstance(body.get("bids"), list)
                or not isinstance(body.get("asks"), list)
            ):
                raise AdapterError("Polymarket order book lacks bids or asks")
            outcomes = tuple(
                ParsedOutcome(str(side), str(side), str(levels[0].get("price", "")))
                for side, levels in (("bid", body["bids"]), ("ask", body["asks"]))
                if levels and isinstance(levels[0], dict)
            )
            if not outcomes:
                raise AdapterError("Polymarket order book has no usable top of book")
            asset = str(body.get("asset_id") or request.params.get("token_id") or "")
            return (
                ParsedMarket(
                    str(body.get("market", "")),
                    asset,
                    "order book",
                    outcomes,
                    _timestamp(body.get("timestamp")),
                ),
            )

        if not isinstance(body, list):
            raise AdapterError("Polymarket discovery response must be an array")
        result: list[ParsedMarket] = []
        for row in body:
            if not isinstance(row, dict):
                continue
            market_key = str(row.get("conditionId") or row.get("id") or "")
            tokens = row.get("clobTokenIds") or []
            outcomes_raw = row.get("outcomes") or []
            prices_raw = row.get("outcomePrices") or []
            if isinstance(tokens, str):
                tokens = _json(tokens.encode())
            if isinstance(outcomes_raw, str):
                outcomes_raw = _json(outcomes_raw.encode())
            if isinstance(prices_raw, str):
                prices_raw = _json(prices_raw.encode())
            if not market_key or not isinstance(tokens, list) or not isinstance(outcomes_raw, list):
                continue
            outcomes = tuple(
                ParsedOutcome(
                    str(tokens[i]),
                    str(name),
                    str(prices_raw[i])
                    if isinstance(prices_raw, list) and i < len(prices_raw)
                    else "",
                )
                for i, name in enumerate(outcomes_raw)
                if i < len(tokens)
            )
            result.append(
                ParsedMarket(
                    str(row.get("eventId") or market_key),
                    market_key,
                    str(row.get("question") or ""),
                    outcomes,
                    _timestamp(row.get("updatedAt")),
                )
            )
        return tuple(result)


class KalshiAdapter:
    provider_slug = "kalshi"
    venue_slug = "kalshi"
    base_url = "https://external-api.kalshi.com/trade-api/v2"

    def request_plan(self, context: AdapterContext) -> tuple[RequestSpec, ...]:
        if context.event_id:
            market = quote(context.event_id, safe="")
            return (
                _spec(
                    "kalshi-orderbook",
                    f"{self.base_url}/markets/{market}/orderbook",
                    {"depth": "10"},
                ),
            )
        params = {"limit": "20", "status": "open"}
        if context.competition:
            params["series_ticker"] = context.competition
        return (_spec("kalshi-discovery", f"{self.base_url}/markets", params),)

    def parse_response(
        self, request: RequestSpec, response: RawResponse
    ) -> tuple[ParsedMarket, ...]:
        body = _json(response.body)
        if request.request_id == "kalshi-orderbook":
            book = body.get("orderbook") if isinstance(body, dict) else None
            if not isinstance(book, dict):
                raise AdapterError("Kalshi order book response lacks orderbook")
            yes, no = book.get("yes"), book.get("no")
            if not isinstance(yes, list) or not isinstance(no, list):
                raise AdapterError("Kalshi order book lacks yes/no bid arrays")
            outcomes = tuple(
                ParsedOutcome(side, side, str(levels[0][0]))
                for side, levels in (("yes", yes), ("no", no))
                if levels and isinstance(levels[0], list) and levels[0]
            )
            market = request.url.split("/markets/", 1)[-1].split("/", 1)[0]
            return (ParsedMarket(market, market, "order book", outcomes),)
        rows = body.get("markets") if isinstance(body, dict) else None
        if not isinstance(rows, list):
            raise AdapterError("Kalshi discovery response lacks markets array")
        return tuple(
            ParsedMarket(
                str(row.get("event_ticker") or row.get("ticker") or ""),
                str(row.get("ticker") or ""),
                str(row.get("title") or ""),
                tuple(
                    ParsedOutcome(k, k, str(row[k]))
                    for k in ("yes_bid_dollars", "yes_ask_dollars")
                    if row.get(k) is not None
                ),
                _timestamp(row.get("updated_time")),
            )
            for row in rows
            if isinstance(row, dict) and row.get("ticker")
        )


class OddsApiAdapter:
    provider_slug = "the-odds-api"
    venue_slug = "odds-api"

    def __init__(self, *, sport: str, region: str = "us", market: str = "h2h") -> None:
        if not sport or region not in {"us", "us2", "uk", "au", "eu"} or market != "h2h":
            raise ValueError(
                "G1 initial Odds API scope requires a sport, one supported region, and h2h"
            )
        self.sport, self.region, self.market = sport, region, market

    def request_plan(self, context: AdapterContext) -> tuple[RequestSpec, ...]:
        return (
            _spec(
                "odds-current",
                f"https://api.the-odds-api.com/v4/sports/{quote(self.sport, safe='')}/odds",
                {
                    "regions": self.region,
                    "markets": self.market,
                    "oddsFormat": "decimal",
                },
            ),
        )

    def parse_response(
        self, request: RequestSpec, response: RawResponse
    ) -> tuple[ParsedMarket, ...]:
        body = _json(response.body)
        if not isinstance(body, list):
            raise AdapterError("Odds API response must be an event array")
        result: list[ParsedMarket] = []
        for event in body:
            if not isinstance(event, dict):
                continue
            event_id = str(event.get("id") or "")
            for bookmaker in event.get("bookmakers", []):
                if not isinstance(bookmaker, dict):
                    continue
                for market in bookmaker.get("markets", []):
                    if not isinstance(market, dict) or market.get("key") != self.market:
                        continue
                    outcomes = tuple(
                        ParsedOutcome(
                            str(item.get("name", "")),
                            str(item.get("name", "")),
                            str(item.get("price", "")),
                        )
                        for item in market.get("outcomes", [])
                        if isinstance(item, dict)
                    )
                    result.append(
                        ParsedMarket(
                            event_id,
                            str(market.get("key", "")),
                            f"{bookmaker.get('key', '')}: {self.market}",
                            outcomes,
                            _timestamp(event.get("commence_time")),
                        )
                    )
        return tuple(result)
