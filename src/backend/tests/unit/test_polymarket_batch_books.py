"""Polymarket binary markets are captured atomically from one POST /books response (G2)."""

import copy
import json
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest

from app.ingest.capture import digest_request
from app.ingest.derivation import parse_retained_response
from app.ingest.http_transport import AsyncHttpTransport
from app.ingest.protocol import (
    AdapterContext,
    AdapterError,
    EmptyOrderBook,
    RawResponse,
    RequestSpec,
    TransportError,
)
from app.ingest.providers import PolymarketAdapter

FIXTURE = json.loads(
    (
        Path(__file__).parents[1] / "fixtures" / "wave2" / "polymarket-books-synthetic.json"
    ).read_text(encoding="utf-8")
)
INSTRUMENTS = tuple(tuple(item) for item in FIXTURE["instruments"])


def _request() -> RequestSpec:
    return PolymarketAdapter().request_plan(AdapterContext("", "", instruments=INSTRUMENTS))[0]


def _parse(books):
    request = _request()
    raw = RawResponse(200, datetime.now(UTC), request.url, {}, json.dumps(books).encode())
    return PolymarketAdapter().parse_response(request, raw)


def test_one_post_reads_every_yes_and_no_token():
    request = _request()
    assert (request.method, request.url) == ("POST", "https://clob.polymarket.com/books")
    assert json.loads(request.body) == [
        {"token_id": token} for _, yes, no in INSTRUMENTS for token in (yes, no)
    ]
    assert request.headers["Content-Type"] == "application/json"


def test_valid_pairs_form_complete_binary_markets_from_their_own_books():
    markets = _parse(FIXTURE["valid"])
    assert [m.provider_market_key for m in markets] == ["0xcond-hold", "0xcond-hike"]
    hold = markets[0]
    assert hold.price_format == "probability"
    assert [(o.provider_outcome_key, o.name) for o in hold.outcomes] == [
        ("tok-hold-yes", "Yes"),
        ("tok-hold-no", "No"),
    ]
    yes, no = hold.outcomes
    assert (yes.bid, yes.ask, yes.last, yes.depth) == ("0.83", "0.84", "0.84", "120")
    # The No quote is the No book's own best bid, not 1 - Yes (which would be 0.16 or 0.17).
    assert (no.bid, no.ask, no.depth) == ("0.16", "0.17", "40")
    # The older of the two book timestamps is the snapshot's provider time.
    assert hold.provider_ts == datetime(2026, 10, 11, 9, 30, tzinfo=UTC)
    assert markets[1].outcomes[1].last is None


def test_missing_side_is_not_inferred_and_leaves_an_incomplete_market():
    books = [book for book in FIXTURE["valid"] if book["asset_id"] != "tok-hold-no"]
    hold = _parse(books)[0]
    assert [o.provider_outcome_key for o in hold.outcomes] == ["tok-hold-yes"]
    assert hold.provider_ts is None


def test_side_without_bids_is_omitted_rather_than_quoted_from_its_ask():
    books = copy.deepcopy(FIXTURE["valid"])
    books[1]["bids"] = []
    hold = _parse(books)[0]
    assert [o.name for o in hold.outcomes] == ["Yes"]


def test_all_books_empty_is_an_empty_order_book_exclusion():
    books = copy.deepcopy(FIXTURE["valid"])
    for book in books:
        book["bids"], book["asks"] = [], []
    with pytest.raises(EmptyOrderBook):
        _parse(books)
    request = _request()
    raw = RawResponse(200, datetime.now(UTC), request.url, {}, json.dumps(books).encode())
    parsed = parse_retained_response(PolymarketAdapter(), request, raw)
    assert parsed.exclusion_reason == "empty_order_book"


@pytest.mark.parametrize(
    "mutate",
    [
        lambda books: books[1].update(market="0xcond-hike"),
        lambda books: books.append(dict(books[0])),
        lambda books: books[0].update(asset_id="tok-unrequested"),
        lambda books: books[0].pop("bids"),
        lambda books: books[0].update(bids=[{"price": "1.2", "size": "1"}]),
        lambda books: books[0].update(bids=[{"price": "0.9", "size": "1"}]),
        lambda books: books.__setitem__(0, "not-an-object"),
    ],
    ids=[
        "mismatched-market",
        "duplicate-token",
        "unrequested-token",
        "missing-bids",
        "out-of-range",
        "crossed",
        "non-object",
    ],
)
def test_malformed_or_mismatched_books_are_refused(mutate):
    books = copy.deepcopy(FIXTURE["valid"])
    mutate(books)
    with pytest.raises(AdapterError) as refused:
        _parse(books)
    assert not isinstance(refused.value, EmptyOrderBook)
    request = _request()
    raw = RawResponse(200, datetime.now(UTC), request.url, {}, json.dumps(books).encode())
    assert parse_retained_response(PolymarketAdapter(), request, raw).exclusion_reason == (
        "malformed_payload"
    )


def test_non_array_response_is_malformed():
    with pytest.raises(AdapterError):
        _parse({"error": "x"})


@pytest.mark.parametrize(
    "instruments",
    [(("c", "y"),), (("c", "y", ""),), (("c1", "t", "u"), ("c2", "t", "v"))],
)
def test_instrument_shape_is_validated_before_any_request(instruments):
    with pytest.raises(AdapterError):
        PolymarketAdapter().request_plan(AdapterContext("", "", instruments=instruments))


def test_request_digest_covers_the_batch_body_and_leaves_bodyless_digests_unchanged():
    request = _request()
    with_body = digest_request(request.method, request.url, body=request.body)
    other = digest_request(request.method, request.url, body=b"[]")
    assert with_body != other
    assert digest_request("GET", "https://x.example/a") == digest_request(
        "GET", "https://x.example/a", body=None
    )


@pytest.mark.asyncio
async def test_transport_sends_the_exact_body_and_only_allows_the_read_only_post():
    seen = {}

    async def sender(method, url, **kwargs):
        seen.update(method=method, url=url, content=kwargs.get("content"))
        return httpx.Response(200, request=httpx.Request(method, url), content=b"[]")

    request = _request()
    await AsyncHttpTransport(sender).send(request)
    assert seen == {"method": "POST", "url": request.url, "content": request.body}

    for refused in (
        RequestSpec("x", "depth", "POST", "https://clob.polymarket.com/book", {}, {}, {}, b"[]"),
        RequestSpec("x", "depth", "POST", "https://clob.polymarket.com/books", {}, {}, {}, None),
        RequestSpec("x", "depth", "GET", "https://clob.polymarket.com/books", {}, {}, {}, b"[]"),
        RequestSpec("x", "depth", "DELETE", "https://clob.polymarket.com/books", {}, {}, {}),
    ):
        with pytest.raises(TransportError) as error:
            await AsyncHttpTransport(sender).send(refused)
        assert error.value.category == "endpoint_rejected"
