"""Targeted event discovery is bounded, redacted, rule-based and never an automatic mapping."""

import json

import httpx
import pytest

from app.ingest.g1_targeted import (
    Bracket,
    main,
    pair_brackets,
    parse_rate_bracket,
    run_targeted_discovery,
)


@pytest.mark.parametrize(
    ("label", "expected"),
    [
        ("Fed maintains rate", Bracket("hold", 0, "exactly")),
        ("No change", Bracket("hold", 0, "exactly")),
        ("Cut 25bps", Bracket("cut", 25, "exactly")),
        ("25 bps decrease", Bracket("cut", 25, "exactly")),
        ("Cut >25bps", Bracket("cut", 25, "more_than")),
        ("50+ bps decrease", Bracket("cut", 50, "at_least")),
        ("Hike >25bps", Bracket("hike", 25, "more_than")),
        ("50+ bps increase", Bracket("hike", 50, "at_least")),
        ("25 bps increase", Bracket("hike", 25, "exactly")),
        ("Emergency meeting", None),
        ("Cut", None),
    ],
)
def test_rate_brackets_are_parsed_from_explicit_wording_only(label, expected):
    assert parse_rate_bracket(label) == expected


def _side(market_id, label):
    bracket = parse_rate_bracket(label)
    return {
        "provider_market_id": market_id,
        "bracket_label": label,
        "parsed_bracket": bracket.as_dict() if bracket else None,
    }


def _ids(rows):
    return {(row["kalshi_market_id"], row["polymarket_market_id"]) for row in rows}


def test_pairs_are_classified_for_review_without_mapping_or_equivalence():
    kalshi = [_side("k-hold", "Fed maintains rate"), _side("k-c26", "Cut >25bps")]
    polymarket = [
        _side("p-hold", "No change"),
        _side("p-c50", "50+ bps decrease"),
        _side("p-odd", "Emergency meeting"),
    ]
    pairs = pair_brackets(kalshi, polymarket)
    assert _ids(pairs["exact_bracket_candidates"]) == {("k-hold", "p-hold")}
    assert _ids(pairs["possible_candidates_needing_review"]) == {
        ("k-c26", "p-c50"),
        ("k-hold", "p-odd"),
        ("k-c26", "p-odd"),
    }
    assert len(pairs["rejected_pairs"]) == 2
    for rows in pairs.values():
        assert all(row["automatic_mapping"] is False for row in rows)
        assert all(row["settlement_equivalence"] == "not_asserted" for row in rows)


def test_more_than_and_at_least_are_not_paired_across_directions_or_wrong_offsets():
    kalshi = [_side("k", "Hike >25bps")]
    polymarket = [_side("p1", "50+ bps decrease"), _side("p2", "75+ bps increase")]
    pairs = pair_brackets(kalshi, polymarket)
    assert pairs["possible_candidates_needing_review"] == []
    assert len(pairs["rejected_pairs"]) == 2


KALSHI_EVENT = {
    "event": {
        "event_ticker": "KXFEDDECISION-26OCT",
        "series_ticker": "KXFEDDECISION",
        "title": "Fed decision in Oct 2026?",
        "strike_date": "2026-10-28T18:00:00Z",
        "mutually_exclusive": True,
        "settlement_sources": [
            {"name": "Federal Reserve", "url": "https://www.federalreserve.gov"}
        ],
        "markets": [
            {
                "ticker": "KXFEDDECISION-26OCT-H0",
                "event_ticker": "KXFEDDECISION-26OCT",
                "yes_sub_title": "Fed maintains rate",
                "rules_primary": "Resolves Yes on a hike of 0bps.",
                "yes_bid_dollars": "0.8400",
                "yes_ask_dollars": "0.8500",
                "close_time": "2026-10-28T17:55:00Z",
                "status": "active",
            },
            {"ticker": "KXMVECROSS-1", "event_ticker": "KXFEDDECISION-26OCT"},
        ],
    }
}
POLYMARKET_EVENT = {
    "id": "606422",
    "title": "Fed Decision in October?",
    "endDate": "2026-10-29T03:59:00Z",
    "description": "Upper bound of the target range.",
    "markets": [
        {
            "conditionId": "0xhold",
            "question": "Will there be no change?",
            "groupItemTitle": "No change",
            "outcomes": '["Yes", "No"]',
            "clobTokenIds": '["tok-yes", "tok-no"]',
            "description": "Upper bound of the target range.",
            "bestBid": 0.83,
            "bestAsk": 0.84,
        }
    ],
}


@pytest.mark.asyncio
async def test_targeted_discovery_reads_named_events_books_and_records_empty_book():
    calls = []
    secret = "never-report-this-body-sentinel"

    async def sender(method, url, **kwargs):
        parsed = httpx.URL(url)
        calls.append((parsed.host, parsed.path))
        if parsed.path.endswith("/events/KXFEDDECISION-26OCT"):
            assert kwargs["params"] == {"with_nested_markets": "true"}
            body = {**KALSHI_EVENT, "noise": secret}
        elif parsed.path == "/events/606422":
            body = POLYMARKET_EVENT
        elif parsed.host == "external-api.kalshi.com":
            body = {"orderbook_fp": {"yes_dollars": [], "no_dollars": []}}
        else:
            body = {
                "market": "0xhold",
                "asset_id": "tok-yes",
                "timestamp": 1791711000000,
                "bids": [{"price": "0.83", "size": "100"}],
                "asks": [{"price": "0.84", "size": "50"}],
            }
        return httpx.Response(
            200,
            request=httpx.Request(method, url),
            content=json.dumps(body).encode(),
            headers={"x-ratelimit-remaining": "42", "set-cookie": "drop-me"},
        )

    report = await run_targeted_discovery(
        kalshi_event="KXFEDDECISION-26OCT",
        polymarket_event_id="606422",
        ceiling=4,
        books_per_venue=1,
        sender=sender,
    )
    assert len(calls) == report["scope"]["attempts_consumed"] == 4
    assert report["scope"]["odds_api_calls"] == 0
    assert report["market_counts"] == {"kalshi": 1, "polymarket": 1}
    assert report["excluded_markets"] == [
        {"provider": "kalshi", "id": "KXMVECROSS-1", "reason": "multivariate"}
    ]
    kalshi = report["markets"]["kalshi"][0]
    assert kalshi["orderbook_sample"]["outcome"] == "empty_order_book"
    assert kalshi["settlement_wording"] == ["Resolves Yes on a hike of 0bps."]
    polymarket = report["markets"]["polymarket"][0]
    assert polymarket["orderbook_sample"]["quotes"][0]["bid"] == "0.83"
    assert polymarket["orderbook_sample"]["provider_timestamp"] == "2026-10-11T09:30:00Z"
    assert [entry["outcome"] for entry in report["request_evidence"]] == [
        "http_ok",
        "http_ok",
        "empty_order_book",
        "http_ok",
    ]
    assert all(
        entry["headers"] == {"x-ratelimit-remaining": "42"} for entry in report["request_evidence"]
    )
    assert len(report["candidate_pairs"]["exact_bracket_candidates"]) == 1
    rendered = json.dumps(report)
    assert secret not in rendered
    assert "drop-me" not in rendered


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"kalshi_event": "KXMVECROSSCATEGORY-1"}, "multivariate"),
        ({"kalshi_event": "../markets"}, "plain public identifier"),
        ({"polymarket_event_id": "fed?x=1"}, "numeric"),
        ({"ceiling": 13}, "ceiling"),
        ({"ceiling": 5, "books_per_venue": 2}, "ceiling"),
        ({"books_per_venue": 6, "ceiling": 12}, "books per venue"),
    ],
)
async def test_targeted_discovery_validates_before_any_request(overrides, message):
    async def sender(*args, **kwargs):
        raise AssertionError("must validate before network request")

    arguments = {
        "kalshi_event": "KXFEDDECISION-26OCT",
        "polymarket_event_id": "606422",
        "ceiling": 4,
        "books_per_venue": 1,
        **overrides,
    }
    with pytest.raises(ValueError, match=message):
        await run_targeted_discovery(**arguments, sender=sender)


def test_targeted_cli_requires_execute_and_preserves_prior_report(tmp_path):
    base = [
        "--g1-targeted",
        "--kalshi-event",
        "KXFEDDECISION-26OCT",
        "--polymarket-event-id",
        "606422",
        "--max-attempts",
        "4",
        "--books",
        "1",
        "--report",
    ]
    with pytest.raises(SystemExit, match="--execute"):
        main([*base, str(tmp_path / "report.json")])
    prior = tmp_path / "prior.json"
    prior.write_text("prior", encoding="utf-8")
    with pytest.raises(SystemExit, match="already exists"):
        main([*base, str(prior), "--execute"])
    assert prior.read_text(encoding="utf-8") == "prior"


def test_settlement_wording_is_not_cut_at_the_shared_discovery_cap():
    from app.ingest.g1_targeted import _polymarket_market

    clause = "If no statement is released by the end date, this market resolves to No change."
    long_rules = "x" * 1500 + clause
    market = _polymarket_market({"conditionId": "0x1", "description": long_rules})
    assert market["settlement_wording"] == [long_rules]
