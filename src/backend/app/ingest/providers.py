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


def _polymarket_books_request(
    clob_url: str, instruments: tuple[tuple[str, ...], ...]
) -> RequestSpec:
    """One POST /books read for every approved binary market's Yes and No token books."""
    tokens: list[str] = []
    for item in instruments:
        if len(item) != 3 or not all(item):
            raise AdapterError("Polymarket instruments must be (condition, yes_token, no_token)")
        tokens.extend(item[1:])
    if len(set(tokens)) != len(tokens):
        raise AdapterError("Polymarket instrument tokens must be distinct")
    body = json.dumps([{"token_id": token} for token in tokens], separators=(",", ":")).encode()
    spec = _spec(
        "polymarket-books",
        f"{clob_url}/books",
        context={"instruments": json.dumps([list(item) for item in instruments])},
    )
    return RequestSpec(
        spec.request_id,
        "depth",
        "POST",
        spec.url,
        {**spec.headers, "Content-Type": "application/json"},
        {},
        spec.context,
        body,
    )


def _best_level(levels: list[Any], *, highest: bool, label: str) -> tuple[Decimal, Decimal] | None:
    parsed = []
    for level in levels:
        if not isinstance(level, dict) or "price" not in level or "size" not in level:
            raise AdapterError(f"Polymarket {label} level is malformed")
        price = _decimal(level["price"], label=f"{label} price")
        size = _decimal(level["size"], label=f"{label} size")
        if not Decimal(0) <= price <= Decimal(1) or size < 0:
            raise AdapterError(f"Polymarket {label} level is out of range")
        parsed.append((price, size))
    if not parsed:
        return None
    return (max if highest else min)(parsed, key=lambda level: level[0])


def _parse_polymarket_books(request: RequestSpec, body: Any) -> tuple[ParsedMarket, ...]:
    """Assemble each binary market from its own Yes and No books returned in one response.

    A market is complete only when both requested token books are present with resting bids; a
    missing or bid-less side is omitted (never inferred), so normalisation records the market as
    an incomplete outcome set. Identity mismatches are malformed provider data.
    """
    try:
        instruments = [tuple(item) for item in json.loads(request.context["instruments"])]
    except (KeyError, TypeError, ValueError):
        raise AdapterError("Polymarket books request lacks its instrument context") from None
    if not isinstance(body, list):
        raise AdapterError("Polymarket books response must be an array")
    expected = {
        token: (cond, side)
        for cond, yes, no in instruments
        for side, token in (("Yes", yes), ("No", no))
    }
    books: dict[str, dict[str, Any]] = {}
    for book in body:
        if not isinstance(book, dict) or not isinstance(book.get("asset_id"), str):
            raise AdapterError("Polymarket book entry lacks asset_id")
        asset = book["asset_id"]
        if asset not in expected or asset in books:
            raise AdapterError("Polymarket books response has an unrequested or duplicate token")
        if str(book.get("market") or "") != expected[asset][0]:
            raise AdapterError("Polymarket book market does not match the requested condition")
        if not all(isinstance(book.get(side), list) for side in ("bids", "asks")):
            raise AdapterError("Polymarket order book lacks bids or asks")
        books[asset] = book
    if books and all(not book["bids"] and not book["asks"] for book in books.values()):
        raise EmptyOrderBook("Polymarket books have no resting levels")

    markets = []
    for cond, yes, no in instruments:
        outcomes, stamps = [], []
        for side, token in (("Yes", yes), ("No", no)):
            book = books.get(token)
            if book is None:
                continue
            bid = _best_level(book["bids"], highest=True, label="bid")
            ask = _best_level(book["asks"], highest=False, label="ask")
            if bid is not None and ask is not None and bid[0] > ask[0]:
                raise AdapterError("Polymarket book is crossed")
            last_raw = book.get("last_trade_price")
            last = (
                _decimal(last_raw, label="last trade price") if last_raw not in (None, "") else None
            )
            stamp = _timestamp(book.get("timestamp"))
            if stamp is not None:
                stamps.append(stamp)
            if bid is None:
                continue  # no own bid: this side cannot be quoted
            outcomes.append(
                ParsedOutcome(
                    token,
                    side,
                    str(bid[0]),
                    bid=str(bid[0]),
                    ask=str(ask[0]) if ask else None,
                    last=str(last) if last is not None else None,
                    depth=str(bid[1]),
                )
            )
        markets.append(
            ParsedMarket(
                cond,
                cond,
                "Polymarket binary market",
                tuple(outcomes),
                min(stamps) if len(stamps) == 2 else None,
                "probability",
            )
        )
    return tuple(markets)


class PolymarketAdapter:
    """Gamma discovery plus public CLOB book reads; a token is one market outcome."""

    provider_slug = "polymarket"
    venue_slug = "polymarket"
    base_url = "https://gamma-api.polymarket.com"
    clob_url = "https://clob.polymarket.com"

    def request_plan(self, context: AdapterContext) -> tuple[RequestSpec, ...]:
        if context.instruments:
            return (_polymarket_books_request(self.clob_url, context.instruments),)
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
        if request.request_id == "polymarket-books":
            return _parse_polymarket_books(request, body)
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
        if context.instruments:
            if any(len(item) != 1 or not item[0] for item in context.instruments):
                raise AdapterError("Kalshi instruments must be single market tickers")
            return tuple(
                _spec(
                    "kalshi-orderbook",
                    f"{self.base_url}/markets/{quote(ticker, safe='')}/orderbook",
                )
                for (ticker,) in context.instruments
            )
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

            ticker = request.url.split("/markets/", 1)[-1].split("/", 1)[0]
            # G2: each outcome is quoted only from its own resting bids. A side with no bids is
            # omitted, never synthesised as the complement of the other side, so a one-sided
            # book reaches normalisation as an incomplete outcome set.
            outcomes = tuple(
                ParsedOutcome(
                    f"{ticker}:{side}",
                    side,
                    str(level[0]),
                    bid=str(level[0]),
                    depth=str(level[1]),
                )
                for side, level in (("YES", best(yes, "YES")), ("NO", best(no, "NO")))
                if level is not None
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
            outcomes = []
            for side, name_key in (("yes", "yes_sub_title"), ("no", "no_sub_title")):
                bid, ask = row.get(f"{side}_bid_dollars"), row.get(f"{side}_ask_dollars")
                if bid is None and ask is None:
                    continue  # never derived from the other side
                bid_d = _decimal(bid, label=f"{side} bid") if bid is not None else None
                ask_d = _decimal(ask, label=f"{side} ask") if ask is not None else None
                mid = (
                    (bid_d + ask_d) / 2
                    if bid_d is not None and ask_d is not None
                    else bid_d
                    if bid_d is not None
                    else ask_d
                )
                outcomes.append(
                    ParsedOutcome(
                        f"{ticker}:{side.upper()}",
                        str(row.get(name_key) or side.upper()),
                        str(mid),
                        str(bid_d) if bid_d is not None else None,
                        str(ask_d) if ask_d is not None else None,
                    )
                )
            result.append(
                ParsedMarket(
                    str(row["event_ticker"]),
                    ticker,
                    str(row.get("title") or ""),
                    tuple(outcomes),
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
