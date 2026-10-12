import errno
import json
import socket
import ssl
from datetime import UTC, datetime

import httpx
import pytest

from app.ingest.http_transport import AsyncHttpTransport
from app.ingest.protocol import (
    AdapterContext,
    AdapterError,
    RawResponse,
    RequestSpec,
    TransportError,
)
from app.ingest.providers import KalshiAdapter, OddsApiAdapter, PolymarketAdapter


def raw(body: bytes, *, status: int = 200, headers: dict[str, str] | None = None) -> RawResponse:
    return RawResponse(status, datetime.now(UTC), "https://safe.example/path", headers or {}, body)


def test_polymarket_public_discovery_and_orderbook_parsing():
    adapter = PolymarketAdapter()
    request = adapter.request_plan(AdapterContext("soccer", ""))[0]
    assert request.url == "https://gamma-api.polymarket.com/markets"
    assert "apiKey" not in request.params
    body = b'[{"id":"m1","conditionId":"c1","eventId":"e1","question":"Winner?","outcomes":"[\\"A\\",\\"B\\"]","clobTokenIds":"[\\"t1\\",\\"t2\\"]","outcomePrices":"[\\"0.4\\",\\"0.6\\"]"}]'
    parsed = adapter.parse_response(request, raw(body))
    assert parsed[0].provider_event_key == "e1"
    assert [item.price for item in parsed[0].outcomes] == ["0.4", "0.6"]
    book_request = adapter.request_plan(AdapterContext("", "", event_id="token/1"))[0]
    assert book_request.url.endswith("/book")
    assert book_request.params["token_id"] == "token/1"
    book = adapter.parse_response(
        book_request,
        raw(
            b'{"market":"c1","asset_id":"token/1","timestamp":"1760123400000","bids":[{"price":"0.41","size":"3"},{"price":"0.44","size":"2"}],"asks":[{"price":"0.48","size":"4"}],"lastTradePrice":"0.46"}'
        ),
    )[0]
    assert len(book.outcomes) == 1
    assert book.outcomes[0].provider_outcome_key == "token/1"
    assert book.outcomes[0].bid == "0.44"
    assert book.outcomes[0].ask == "0.48"
    assert book.outcomes[0].price == "0.46"


def test_kalshi_public_market_and_orderbook_parsing():
    adapter = KalshiAdapter()
    request = adapter.request_plan(AdapterContext("", "SERIES"))[0]
    assert "series_ticker" in request.params
    parsed = adapter.parse_response(
        request,
        raw(
            b'{"markets":[{"ticker":"M1","event_ticker":"E1","title":"Winner","yes_bid_dollars":"0.42","yes_ask_dollars":"0.48"}]}'
        ),
    )
    assert parsed[0].provider_event_key == "E1"
    book = adapter.request_plan(AdapterContext("", "", event_id="M1"))[0]
    parsed_book = adapter.parse_response(
        book,
        raw(b'{"orderbook_fp":{"yes_dollars":[["0.42","10.0"]],"no_dollars":[["0.51","4.0"]]}}'),
    )
    assert [o.provider_outcome_key for o in parsed_book[0].outcomes] == ["M1:YES", "M1:NO"]
    # Each outcome comes from its own side's best bid; neither is the complement of the other.
    assert [(o.bid, o.ask, o.depth) for o in parsed_book[0].outcomes] == [
        ("0.42", None, "10.0"),
        ("0.51", None, "4.0"),
    ]
    assert parsed_book[0].price_format == "probability"


def test_odds_adapter_uses_one_region_and_h2h_and_parses_provider_timestamp():
    adapter = OddsApiAdapter(sport="soccer_epl")
    request = adapter.request_plan(AdapterContext("", ""))[0]
    assert request.params == {"regions": "us", "markets": "h2h", "oddsFormat": "decimal"}
    assert "apiKey" not in request.url + str(request.params)
    body = json.dumps(
        [
            {
                "id": "event1",
                "commence_time": "2026-10-11T10:00:00Z",
                "bookmakers": [
                    {
                        "key": "book1",
                        "last_update": "2026-10-11T09:30:00Z",
                        "markets": [
                            {
                                "key": "h2h",
                                "outcomes": [
                                    {"name": "Home", "price": 1.8},
                                    {"name": "Away", "price": 2.1},
                                ],
                            }
                        ],
                    }
                ],
            }
        ]
    ).encode()
    parsed = adapter.parse_response(request, raw(body))
    assert parsed[0].provider_event_key == "event1"
    assert parsed[0].provider_ts == datetime(2026, 10, 11, 9, 30, tzinfo=UTC)
    assert parsed[0].provider_market_key == "event1:book1:h2h"
    assert parsed[0].outcomes[0].provider_outcome_key == "event1:book1:h2h:Home"


def test_odds_api_multi_event_same_bookmaker_has_distinct_market_and_outcome_keys():
    from app.ingest.derivation import parse_retained_response

    adapter = OddsApiAdapter(sport="soccer_epl")
    request = adapter.request_plan(AdapterContext("", ""))[0]
    fixture = json.dumps(
        [
            {
                "id": event_id,
                "bookmakers": [
                    {
                        "key": "book1",
                        "last_update": "2026-10-11T09:30:00Z",
                        "markets": [
                            {
                                "key": "h2h",
                                "outcomes": [
                                    {"name": "Home", "price": 1.8},
                                    {"name": "Away", "price": 2.1},
                                ],
                            }
                        ],
                    }
                ],
            }
            for event_id in ("event1", "event2")
        ]
    ).encode()

    parsed = parse_retained_response(adapter, request, raw(fixture))

    assert parsed.status == "derived"
    assert len(parsed.markets) == 2
    assert {market.provider_market_key for market in parsed.markets} == {
        "event1:book1:h2h",
        "event2:book1:h2h",
    }
    assert (
        len(
            {
                outcome.provider_outcome_key
                for market in parsed.markets
                for outcome in market.outcomes
            }
        )
        == 4
    )


@pytest.mark.parametrize(
    "adapter,request_spec,body",
    [
        (PolymarketAdapter(), PolymarketAdapter().request_plan(AdapterContext("", ""))[0], b"{}"),
        (KalshiAdapter(), KalshiAdapter().request_plan(AdapterContext("", ""))[0], b"{}"),
        (
            OddsApiAdapter(sport="soccer_epl"),
            OddsApiAdapter(sport="soccer_epl").request_plan(AdapterContext("", ""))[0],
            b"{}",
        ),
    ],
)
def test_malformed_provider_shapes_are_refused(adapter, request_spec, body):
    with pytest.raises(AdapterError):
        adapter.parse_response(request_spec, raw(body))


@pytest.mark.asyncio
async def test_transport_redacts_key_from_response_url_and_preserves_quota_headers():
    async def sender(method, url, **kwargs):
        assert kwargs["headers"]["Accept-Encoding"] == "identity"
        assert kwargs["params"]["apiKey"] == "secret-test-value"
        return httpx.Response(
            200,
            request=httpx.Request(method, url, params=kwargs["params"]),
            content=b"[]",
            headers={"x-requests-used": "1", "x-requests-last": "1"},
        )

    request = OddsApiAdapter(sport="soccer_epl").request_plan(AdapterContext("", ""))[0]
    result = await AsyncHttpTransport(sender).send(request, odds_api_key="secret-test-value")
    assert "secret-test-value" not in result.response.response_url
    assert result.response.headers["x-requests-used"] == "1"
    assert result.response.body == b"[]"


@pytest.mark.asyncio
async def test_transport_does_not_leak_timeout_exception_text():
    async def sender(*args, **kwargs):
        raise httpx.ReadTimeout("apiKey=do-not-leak")

    request = PolymarketAdapter().request_plan(AdapterContext("", ""))[0]
    from app.ingest.protocol import TransportError

    with pytest.raises(TransportError) as exc:
        await AsyncHttpTransport(sender).send(request)
    assert "do-not-leak" not in str(exc.value)
    assert exc.value.category == "read_timeout"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("exception", "category"),
    [
        (httpx.ConnectTimeout("url?apiKey=hidden"), "connection_timeout"),
        (httpx.ReadTimeout("url?apiKey=hidden"), "read_timeout"),
        (httpx.ProxyError("url?apiKey=hidden"), "proxy_failure"),
        (httpx.ConnectError("url?apiKey=hidden"), "connect_failure"),
    ],
)
async def test_transport_classifies_failures_without_exception_text(exception, category):
    async def sender(*args, **kwargs):
        raise exception

    request = PolymarketAdapter().request_plan(AdapterContext("", ""))[0]
    with pytest.raises(TransportError) as caught:
        await AsyncHttpTransport(sender).send(request)
    assert caught.value.category == category
    assert "hidden" not in str(caught.value)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("cause", "category"),
    [
        (socket.gaierror(socket.EAI_NONAME, "secret.example?apiKey=hidden"), "dns_failure"),
        (ssl.SSLCertVerificationError("secret.example?apiKey=hidden"), "tls_certificate_failure"),
        (OSError(errno.ECONNREFUSED, "secret.example?apiKey=hidden"), "connection_refused"),
    ],
)
async def test_transport_classifies_nested_connect_causes_without_text(cause, category):
    error = httpx.ConnectError("secret.example?apiKey=hidden")
    error.__cause__ = cause

    async def sender(*args, **kwargs):
        raise error

    request = PolymarketAdapter().request_plan(AdapterContext("", ""))[0]
    with pytest.raises(TransportError) as caught:
        await AsyncHttpTransport(sender).send(request)
    assert caught.value.category == category
    assert "hidden" not in str(caught.value)


@pytest.mark.asyncio
async def test_transport_disables_redirects_and_rejects_unapproved_endpoint():
    async def sender(method, url, **kwargs):
        assert kwargs["follow_redirects"] is False
        return httpx.Response(
            302,
            request=httpx.Request(method, url, params=kwargs["params"]),
            headers={"location": "https://attacker.example/?apiKey=secret"},
        )

    request = PolymarketAdapter().request_plan(AdapterContext("", ""))[0]
    response = await AsyncHttpTransport(sender).send(request)
    assert response.response.status == 302
    unsafe = RequestSpec("unsafe", "discovery", "GET", "http://example.com/", {}, {})
    with pytest.raises(TransportError) as endpoint:
        await AsyncHttpTransport(sender).send(unsafe)
    assert endpoint.value.category == "endpoint_rejected"


@pytest.mark.asyncio
async def test_transport_rejects_response_from_unapproved_redirect_host():
    async def sender(method, url, **kwargs):
        return httpx.Response(
            200,
            request=httpx.Request("GET", "https://attacker.example/collected"),
            content=b"secret body",
        )

    request = PolymarketAdapter().request_plan(AdapterContext("", ""))[0]
    with pytest.raises(TransportError) as rejected:
        await AsyncHttpTransport(sender).send(request)
    assert rejected.value.category == "redirect_rejected"


@pytest.mark.parametrize(
    "body",
    [
        b'{"orderbook_fp":{"yes_dollars":[],"no_dollars":[]}}',
        b'{"orderbook_fp":{"yes_dollars":null,"no_dollars":null}}',
        b'{"orderbook_fp":{}}',
    ],
)
def test_kalshi_valid_empty_orderbook_is_empty_not_malformed(body):
    from app.ingest.derivation import parse_retained_response
    from app.ingest.protocol import EmptyOrderBook

    adapter = KalshiAdapter()
    book = adapter.request_plan(AdapterContext("", "", event_id="M1"))[0]
    with pytest.raises(EmptyOrderBook):
        adapter.parse_response(book, raw(body))
    parsed = parse_retained_response(adapter, book, raw(body))
    assert (parsed.status, parsed.exclusion_reason, parsed.markets) == (
        "excluded",
        "empty_order_book",
        (),
    )


@pytest.mark.parametrize(
    "body",
    [
        b'{"orderbook_fp":{"yes_dollars":"none","no_dollars":[]}}',
        b'{"orderbook_fp":{"yes_dollars":[["0.4"]],"no_dollars":[]}}',
        b'{"orderbook":{"yes":[],"no":[]}}',
        b"not-json",
    ],
)
def test_kalshi_structurally_invalid_orderbook_remains_malformed(body):
    from app.ingest.derivation import parse_retained_response

    adapter = KalshiAdapter()
    book = adapter.request_plan(AdapterContext("", "", event_id="M1"))[0]
    parsed = parse_retained_response(adapter, book, raw(body))
    assert parsed.exclusion_reason == "malformed_payload"


def test_kalshi_one_sided_orderbook_quotes_only_the_observed_side():
    adapter = KalshiAdapter()
    book = adapter.request_plan(AdapterContext("", "", event_id="M1"))[0]
    parsed = adapter.parse_response(
        book, raw(b'{"orderbook_fp":{"yes_dollars":null,"no_dollars":[["0.70","5"]]}}')
    )
    # No YES outcome is synthesised from the NO book.
    assert [(o.provider_outcome_key, o.bid) for o in parsed[0].outcomes] == [("M1:NO", "0.70")]


def test_kalshi_discovery_never_derives_no_from_yes():
    adapter = KalshiAdapter()
    request = adapter.request_plan(AdapterContext("", "SERIES"))[0]
    only_yes = adapter.parse_response(
        request,
        raw(
            b'{"markets":[{"ticker":"M1","event_ticker":"E1","yes_bid_dollars":"0.42","yes_ask_dollars":"0.48"}]}'
        ),
    )
    assert [o.provider_outcome_key for o in only_yes[0].outcomes] == ["M1:YES"]
    both = adapter.parse_response(
        request,
        raw(
            b'{"markets":[{"ticker":"M1","event_ticker":"E1","yes_bid_dollars":"0.42","yes_ask_dollars":"0.48","no_bid_dollars":"0.52","no_ask_dollars":"0.58"}]}'
        ),
    )
    assert [(o.bid, o.ask) for o in both[0].outcomes] == [("0.42", "0.48"), ("0.52", "0.58")]


def test_kalshi_instruments_plan_one_orderbook_read_per_approved_ticker():
    plan = KalshiAdapter().request_plan(AdapterContext("", "", instruments=(("KX-A",), ("KX-B",))))
    assert [r.url.rsplit("/", 2)[-2] for r in plan] == ["KX-A", "KX-B"]
    assert all(r.method == "GET" and r.body is None for r in plan)
    with pytest.raises(AdapterError):
        KalshiAdapter().request_plan(AdapterContext("", "", instruments=(("A", "B"),)))


def test_polymarket_empty_book_without_last_trade_is_empty_not_malformed():
    from app.ingest.derivation import parse_retained_response

    adapter = PolymarketAdapter()
    book = adapter.request_plan(AdapterContext("", "", event_id="t1"))[0]
    empty = raw(b'{"market":"c1","asset_id":"t1","bids":[],"asks":[]}')
    assert parse_retained_response(adapter, book, empty).exclusion_reason == "empty_order_book"
    with_last = raw(b'{"market":"c1","asset_id":"t1","bids":[],"asks":[],"lastTradePrice":"0.3"}')
    assert parse_retained_response(adapter, book, with_last).status == "derived"
