"""G1b-syn request plans and parsers run without live-provider dependencies."""

from __future__ import annotations

import json
import re
import socket
from datetime import UTC, datetime
from pathlib import Path

import pytest

from app.ingest.derivation import parse_retained_response
from app.ingest.fixture_recorder import read_fixture, write_fixture
from app.ingest.protocol import AdapterContext, RawResponse, RequestSpec
from app.ingest.synthetic_adapters import (
    FixtureAdapterError,
    SyntheticAlphaAdapter,
    SyntheticBetaAdapter,
)

pytestmark = pytest.mark.req("BR-03", "DATA-01", level="foundation")

FIXTURES = Path(__file__).parents[1] / "fixtures" / "wave2"
NOW = datetime(2026, 10, 10, 9, 0, tzinfo=UTC)


@pytest.fixture(params=[SyntheticAlphaAdapter(), SyntheticBetaAdapter()])
def adapter(request):
    return request.param


def _bulk_fixture(adapter) -> bytes:
    name = (
        "synthetic_alpha_bulk_quotes.json"
        if isinstance(adapter, SyntheticAlphaAdapter)
        else "synthetic_beta_bulk_quotes.json"
    )
    return (FIXTURES / name).read_bytes()


def _response(request: RequestSpec, body: bytes | None = None) -> RawResponse:
    if body is None:
        body = json.dumps({"kind": request.kind, "events": []}, separators=(",", ":")).encode()
    return RawResponse(
        status=200,
        received_at=NOW,
        response_url=request.url,
        headers={"Content-Type": "application/json"},
        body=body,
    )


def test_each_adapter_has_provider_specific_requests_for_all_request_kinds(adapter):
    plan = adapter.request_plan(AdapterContext("football", "cup"))

    assert {item.kind for item in plan} == {"discovery", "pagination", "bulk_quotes", "depth"}
    assert len(plan) == 4
    assert len({item.request_id for item in plan}) == len(plan)
    assert all(item.headers["Accept-Encoding"] == "identity" for item in plan)
    assert all(not hasattr(item, "cadence_seconds") for item in plan)


def test_provider_request_plans_do_not_assume_uniform_routes_or_parameters():
    context = AdapterContext("football", "cup", event_id="event-7")
    alpha = SyntheticAlphaAdapter().request_plan(context)
    beta = SyntheticBetaAdapter().request_plan(context)

    assert [item.kind for item in alpha] == [item.kind for item in beta]
    assert [item.url for item in alpha] != [item.url for item in beta]
    assert alpha[2].params != beta[2].params
    assert alpha[3].params != beta[3].params


def test_retained_multi_market_fixture_parses_all_markets_and_outcomes(adapter):
    bulk = next(
        item
        for item in adapter.request_plan(AdapterContext("football", "cup"))
        if item.kind == "bulk_quotes"
    )
    markets = adapter.parse_response(bulk, _response(bulk, _bulk_fixture(adapter)))

    assert len(markets) == 2
    assert [market.provider_market_key for market in markets] == [
        market["key"] for market in json.loads(_bulk_fixture(adapter))["markets"]
    ]
    assert all(market.provider_event_key for market in markets)
    expected_counts = [3, 2] if isinstance(adapter, SyntheticAlphaAdapter) else [2, 2]
    assert [len(market.outcomes) for market in markets] == expected_counts


def test_repeatable_derivation_parser_enumerates_every_market_without_mutating_body(adapter):
    bulk = next(
        item
        for item in adapter.request_plan(AdapterContext("football", "cup"))
        if item.kind == "bulk_quotes"
    )
    body = _bulk_fixture(adapter)
    response = _response(bulk, body)
    parsed = parse_retained_response(adapter, bulk, response)
    repeated = parse_retained_response(adapter, bulk, response)

    expected = tuple(m.provider_market_key for m in adapter.parse_response(bulk, response))
    assert parsed.status == repeated.status == "derived"
    assert parsed.exclusion_reason is repeated.exclusion_reason is None
    assert tuple(m.provider_market_key for m in parsed.markets) == expected
    assert tuple(m.provider_market_key for m in repeated.markets) == expected
    assert response.body == body


def test_repeatable_derivation_parser_records_empty_and_malformed_responses(adapter):
    bulk = next(
        item
        for item in adapter.request_plan(AdapterContext("football", "cup"))
        if item.kind == "bulk_quotes"
    )
    empty = parse_retained_response(
        adapter, bulk, _response(bulk, b'{"event_key":"e","markets":[]}')
    )
    malformed = parse_retained_response(adapter, bulk, _response(bulk, b"not-json"))
    assert (empty.status, empty.exclusion_reason, empty.markets) == (
        "excluded",
        "no_markets_in_payload",
        (),
    )
    assert (malformed.status, malformed.exclusion_reason, malformed.markets) == (
        "excluded",
        "malformed_payload",
        (),
    )


def test_provider_market_timestamp_is_timezone_checked_and_preserved():
    adapter = SyntheticAlphaAdapter()
    request = next(
        item
        for item in adapter.request_plan(AdapterContext("football", "cup"))
        if item.kind == "bulk_quotes"
    )
    body = (
        b'{"event_key":"e","markets":[{"key":"winner","name":"Winner",'
        b'"provider_ts":"2026-10-10T10:00:00+02:00","outcomes":'
        b'[{"key":"home","name":"Home","price":"1.72"}]}]}'
    )
    parsed = adapter.parse_response(request, _response(request, body))
    assert parsed[0].provider_ts == datetime.fromisoformat("2026-10-10T10:00:00+02:00")

    malformed = body.replace(b"+02:00", b"")
    with pytest.raises(FixtureAdapterError, match="timezone"):
        adapter.parse_response(request, _response(request, malformed))


def test_parser_rejects_non_decimal_or_invalid_odds(adapter):
    bulk = next(
        item
        for item in adapter.request_plan(AdapterContext("football", "cup"))
        if item.kind == "bulk_quotes"
    )
    bad = b'{"event_key":"e","markets":[{"key":"m","name":"M","outcomes":[{"key":"x","name":"X","price":"1.0"}]}]}'

    with pytest.raises(FixtureAdapterError, match="greater than 1"):
        adapter.parse_response(bulk, _response(bulk, bad))


def test_recorder_redacts_request_metadata_and_round_trips_response_bytes(tmp_path):
    request = RequestSpec(
        request_id="synthetic.secret-check",
        kind="bulk_quotes",
        method="GET",
        url="https://synthetic.invalid/odds?api_key=fixture-sentinel&market=h2h",
        headers={"Authorization": "Bearer fixture-sentinel", "Accept-Encoding": "identity"},
        params={"access_token": "fixture-sentinel", "market": "h2h"},
    )
    body = b'{"token":"fixture-token-is-response-data"}\n'
    response = RawResponse(
        status=200,
        received_at=NOW,
        response_url=request.url,
        headers={"Content-Type": "application/json"},
        body=body,
    )
    destination = tmp_path / "recording.json"

    write_fixture(destination, request, response)
    rendered = destination.read_text(encoding="utf-8")
    restored_request, restored_response = read_fixture(destination)

    assert "fixture-sentinel" not in rendered
    assert restored_request.url.endswith("market=h2h")
    assert restored_response.body == body


def test_committed_synthetic_fixtures_have_no_credential_patterns():
    patterns = (
        re.compile(
            r"(?i)(?:api[_-]?key|access[_-]?token|authorization|password|secret)\s*[:=]\s*[^\s,]+"
        ),
        re.compile(r"(?i)bearer\s+[a-z0-9._~+/-]+=*"),
    )
    for fixture in FIXTURES.glob("*.json"):
        contents = fixture.read_text(encoding="utf-8")
        assert not any(pattern.search(contents) for pattern in patterns), fixture.name


def test_test_environment_blocks_non_loopback_sockets():
    sock = socket.socket()
    try:
        with pytest.raises(RuntimeError, match="network guard: blocked"):
            sock.connect(("203.0.113.77", 443))
    finally:
        sock.close()
