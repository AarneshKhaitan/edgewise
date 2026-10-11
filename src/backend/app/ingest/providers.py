"""Public, read-only provider request plans and parsers over retained response bytes."""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import Any
from urllib.parse import quote

from app.ingest.protocol import (
    AdapterContext,
    AdapterError,
    EmptyOrderBook,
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
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        # Polymarket CLOB book timestamps are epoch milliseconds.
        return datetime.fromtimestamp(value / 1000, UTC)
    if isinstance(value, str) and re.fullmatch(r"\d{13}", value):
        return datetime.fromtimestamp(int(value) / 1000, UTC)
    if not isinstance(value, str) or not value:
        return None
    try:
        result = datetime.fromisoformat(value)
    except ValueError:
        return None
    return result.replace(tzinfo=UTC) if result.tzinfo is None else result.astimezone(UTC)


def _decimal(value: Any, *, label: str) -> Decimal:
    try:
        parsed = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise AdapterError(f"provider response has invalid {label}") from None
    if not parsed.is_finite():
        raise AdapterError(f"provider response has invalid {label}")
    return parsed


def _spec(
    request_id: str,
    url: str,
    params: dict[str, str] | None = None,
    *,
    context: dict[str, str] | None = None,
) -> RequestSpec:
    return RequestSpec(
        request_id=request_id,
        kind="discovery" if request_id.endswith("discovery") else "depth",
        method="GET",
        url=url,
        headers={"Accept": "application/json", "Accept-Encoding": "identity"},
        params=params or {},
        context=context or {},
    )


class PolymarketAdapter:
    """Gamma discovery plus public CLOB book reads; a token is one market outcome."""

    provider_slug = "polymarket"
    venue_slug = "polymarket"
    base_url = "https://gamma-api.polymarket.com"
    clob_url = "https://clob.polymarket.com"

    def request_plan(self, context: AdapterContext) -> tuple[RequestSpec, ...]:
        if context.event_id:
            # event_id here is the public CLOB asset/token identifier; do not pre-quote
            # query values because the transport performs URL encoding.
            return (
                _spec("polymarket-book", f"{self.clob_url}/book", {"token_id": context.event_id}),
            )
        return (
            _spec(
                "polymarket-discovery",
                f"{self.base_url}/markets",
                {"closed": "false", "limit": "20", "order": "updatedAt", "ascending": "false"},
            ),
        )

    def parse_response(
        self, request: RequestSpec, response: RawResponse
    ) -> tuple[ParsedMarket, ...]:
        body = _json(response.body)
        if request.request_id == "polymarket-book":
            if not isinstance(body, dict) or not all(
                isinstance(body.get(side), list) for side in ("bids", "asks")
            ):
                raise AdapterError("Polymarket order book lacks bids or asks")
            bids, asks = body["bids"], body["asks"]
            for side in (bids, asks):
                if any(
                    not isinstance(level, dict) or "price" not in level or "size" not in level
                    for level in side
                ):
                    raise AdapterError("Polymarket order book level is malformed")
            bid_level = (
                max(bids, key=lambda level: _decimal(level["price"], label="bid")) if bids else None
            )
            ask_level = (
                min(asks, key=lambda level: _decimal(level["price"], label="ask")) if asks else None
            )
            bid = _decimal(bid_level["price"], label="bid") if bid_level else None
            ask = _decimal(ask_level["price"], label="ask") if ask_level else None
            last_raw = body.get("lastTradePrice")
            last = _decimal(last_raw, label="last trade price") if last_raw is not None else None
            if bid is not None and ask is not None:
                price = (bid + ask) / 2
            elif last is not None:
                price = last
            elif bid is not None:
                price = bid
            elif ask is not None:
                price = ask
            else:
                raise EmptyOrderBook("Polymarket order book has no levels or last trade")
            depth = sum(
                (_decimal(level["size"], label="depth") for level in (*bids, *asks)),
                Decimal(0),
            )
            asset = str(body.get("asset_id") or request.params.get("token_id") or "")
            condition = str(body.get("market") or body.get("conditionId") or "")
            if not asset:
                raise AdapterError("Polymarket order book lacks asset_id")
            outcome = ParsedOutcome(
                asset,
                request.context.get("outcome_name", asset),
                str(price),
                str(bid) if bid is not None else None,
                str(ask) if ask is not None else None,
                str(last) if last is not None else None,
                str(depth),
            )
            return (
                ParsedMarket(
                    condition,
                    condition or asset,
                    "CLOB outcome book",
                    (outcome,),
                    _timestamp(body.get("timestamp")),
                    "probability",
                ),
            )

        if not isinstance(body, list):
            raise AdapterError("Polymarket discovery response must be an array")
        result: list[ParsedMarket] = []
        for row in body:
            if not isinstance(row, dict):
                raise AdapterError("Polymarket market entry must be an object")
            market_key = str(row.get("conditionId") or row.get("id") or "")
            tokens, names, prices = (
                row.get("clobTokenIds"),
                row.get("outcomes"),
                row.get("outcomePrices"),
            )
            try:
                tokens = json.loads(tokens) if isinstance(tokens, str) else tokens
                names = json.loads(names) if isinstance(names, str) else names
                prices = json.loads(prices) if isinstance(prices, str) else prices
            except (TypeError, json.JSONDecodeError):
                raise AdapterError("Polymarket outcome arrays are malformed") from None
            if (
                not market_key
                or not isinstance(tokens, list)
                or not isinstance(names, list)
                or len(tokens) != len(names)
                or not tokens
            ):
                raise AdapterError("Polymarket market lacks aligned outcome/token arrays")
            if prices is not None and (not isinstance(prices, list) or len(prices) != len(tokens)):
                raise AdapterError("Polymarket outcomePrices are not aligned to outcomes")
            outcomes = tuple(
                ParsedOutcome(str(token), str(name), str(prices[i]) if prices else "")
                for i, (token, name) in enumerate(zip(tokens, names, strict=True))
            )
            result.append(
                ParsedMarket(
                    str(row.get("eventId") or market_key),
                    market_key,
                    str(row.get("question") or ""),
                    outcomes,
                    _timestamp(row.get("updatedAt")),
                    "probability",
                )
            )
        return tuple(result)


class KalshiAdapter:
    """Unauthenticated public REST market discovery and fixed-point order books."""

    provider_slug = "kalshi"
    venue_slug = "kalshi"
    base_url = "https://external-api.kalshi.com/trade-api/v2"

    def request_plan(self, context: AdapterContext) -> tuple[RequestSpec, ...]:
        if context.event_id:
            market = quote(context.event_id, safe="")
            return (_spec("kalshi-orderbook", f"{self.base_url}/markets/{market}/orderbook"),)
        params = {"limit": "20", "status": "open"}
        if context.competition:
            params["series_ticker"] = context.competition
        return (_spec("kalshi-discovery", f"{self.base_url}/markets", params),)

    def parse_response(
        self, request: RequestSpec, response: RawResponse
    ) -> tuple[ParsedMarket, ...]:
        body = _json(response.body)
        if request.request_id == "kalshi-orderbook":
            wrapper = body.get("orderbook_fp") if isinstance(body, dict) else None
            if not isinstance(wrapper, dict):
                raise AdapterError("Kalshi orderbook response lacks orderbook_fp")
            # An empty side is omitted or null; any other non-list value is malformed.
            yes, no = (
                [] if wrapper.get(side) is None else wrapper[side]
                for side in ("yes_dollars", "no_dollars")
            )
            if not isinstance(yes, list) or not isinstance(no, list):
                raise AdapterError("Kalshi orderbook_fp lacks YES/NO dollar levels")
            if not yes and not no:
                raise EmptyOrderBook("Kalshi order book has no resting levels")

            def best(levels: list[Any], label: str) -> tuple[Decimal, Decimal] | None:
                parsed: list[tuple[Decimal, Decimal]] = []
                for level in levels:
                    if not isinstance(level, list) or len(level) != 2:
                        raise AdapterError(f"Kalshi {label} orderbook level is malformed")
                    price, size = (
                        _decimal(level[0], label=f"{label} price"),
                        _decimal(level[1], label=f"{label} size"),
                    )
                    if not (Decimal(0) <= price <= Decimal(1)) or size < 0:
                        raise AdapterError(f"Kalshi {label} orderbook level is out of range")
                    parsed.append((price, size))
                return max(parsed, key=lambda level: level[0]) if parsed else None

            yes_bid, no_bid = best(yes, "YES"), best(no, "NO")
            yes_ask = Decimal(1) - no_bid[0] if no_bid else None
            yes_mid = (
                (yes_bid[0] + yes_ask) / 2
                if yes_bid and yes_ask
                else yes_bid[0]
                if yes_bid
                else yes_ask
            )
            if yes_mid is None:
                raise AdapterError("Kalshi order book has no usable price")
            ticker = request.url.split("/markets/", 1)[-1].split("/", 1)[0]
            # A binary market is a pair of complementary outcomes, not a YES/NO bid pair.
            outcomes = (
                ParsedOutcome(
                    f"{ticker}:YES",
                    "YES",
                    str(yes_mid),
                    str(yes_bid[0]) if yes_bid else None,
                    str(yes_ask) if yes_ask is not None else None,
                    depth=str(yes_bid[1] if yes_bid else 0),
                ),
                ParsedOutcome(
                    f"{ticker}:NO",
                    "NO",
                    str(Decimal(1) - yes_mid),
                    depth=str(no_bid[1] if no_bid else 0),
                ),
            )
            return (
                ParsedMarket(ticker, ticker, "Kalshi binary market", outcomes, None, "probability"),
            )
        rows = body.get("markets") if isinstance(body, dict) else None
        if not isinstance(rows, list):
            raise AdapterError("Kalshi discovery response lacks markets array")
        result = []
        for row in rows:
            if not isinstance(row, dict) or not row.get("ticker") or not row.get("event_ticker"):
                raise AdapterError("Kalshi market lacks ticker or event_ticker")
            ticker = str(row["ticker"])
            bid, ask = row.get("yes_bid_dollars"), row.get("yes_ask_dollars")
            outcomes = ()
            if bid is not None or ask is not None:
                bid_d = _decimal(bid, label="YES bid") if bid is not None else None
                ask_d = _decimal(ask, label="YES ask") if ask is not None else None
                mid = (
                    (bid_d + ask_d) / 2
                    if bid_d is not None and ask_d is not None
                    else bid_d
                    if bid_d is not None
                    else ask_d
                )
                outcomes = (
                    ParsedOutcome(
                        f"{ticker}:YES",
                        str(row.get("yes_sub_title") or "YES"),
                        str(mid),
                        str(bid_d) if bid_d is not None else None,
                        str(ask_d) if ask_d is not None else None,
                    ),
                    ParsedOutcome(
                        f"{ticker}:NO", str(row.get("no_sub_title") or "NO"), str(Decimal(1) - mid)
                    ),
                )
            result.append(
                ParsedMarket(
                    str(row["event_ticker"]),
                    ticker,
                    str(row.get("title") or ""),
                    outcomes,
                    _timestamp(row.get("updated_time")),
                    "probability",
                )
            )
        return tuple(result)


class OddsApiAdapter:
    provider_slug = "the-odds-api"
    venue_slug = "odds-api"

    def __init__(self, *, sport: str, region: str = "us", market: str = "h2h") -> None:
        if (
            not re.fullmatch(r"[a-z0-9_]+", sport)
            or region not in {"us", "us2", "uk", "au", "eu"}
            or market != "h2h"
        ):
            raise ValueError("G1 initial Odds API scope requires one sport, region, and h2h")
        self.sport, self.region, self.market = sport, region, market

    def request_plan(self, context: AdapterContext) -> tuple[RequestSpec, ...]:
        return (
            _spec(
                "odds-current",
                f"https://api.the-odds-api.com/v4/sports/{quote(self.sport, safe='')}/odds",
                {"regions": self.region, "markets": self.market, "oddsFormat": "decimal"},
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
            if not isinstance(event, dict) or not event.get("id"):
                raise AdapterError("Odds API event lacks id")
            bookmakers = event.get("bookmakers")
            if not isinstance(bookmakers, list):
                raise AdapterError("Odds API event lacks bookmaker array")
            for bookmaker in bookmakers:
                if not isinstance(bookmaker, dict) or not bookmaker.get("key"):
                    raise AdapterError("Odds API bookmaker lacks key")
                markets = bookmaker.get("markets")
                if not isinstance(markets, list):
                    raise AdapterError("Odds API bookmaker lacks market array")
                for market in markets:
                    if not isinstance(market, dict) or market.get("key") != self.market:
                        continue
                    outcomes_raw = market.get("outcomes")
                    if not isinstance(outcomes_raw, list) or not outcomes_raw:
                        raise AdapterError("Odds API h2h market has no outcome set")
                    event_key = str(event["id"])
                    book_key, market_key = str(bookmaker["key"]), str(market["key"])
                    provider_market_key = ":".join(
                        quote(part, safe="") for part in (event_key, book_key, market_key)
                    )
                    outcomes = tuple(
                        ParsedOutcome(
                            f"{provider_market_key}:{quote(str(item.get('name', '')), safe='')}",
                            str(item.get("name", "")),
                            str(item.get("price", "")),
                        )
                        for item in outcomes_raw
                        if isinstance(item, dict)
                    )
                    if len(outcomes) != len(outcomes_raw) or any(
                        not item.name or not item.price for item in outcomes
                    ):
                        raise AdapterError("Odds API outcome is malformed")
                    result.append(
                        ParsedMarket(
                            event_key,
                            provider_market_key,
                            f"{bookmaker.get('title', book_key)} {market_key}",
                            outcomes,
                            _timestamp(bookmaker.get("last_update")),
                            "decimal",
                            book_key,
                            market_key,
                        )
                    )
        return tuple(result)
