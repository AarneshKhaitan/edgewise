"""The G1 cadence measurement is bounded, approved-scope only and writes redacted metrics."""

import json
import os
from pathlib import Path

import httpx
import pytest

from app.ingest.controlled_mapping import MappingArtefactError, load_controlled_mapping
from app.ingest.g1_measure import (
    MEASURE_MAX_REQUESTS,
    main,
    run_measurement,
    write_immutable_report,
)

ROOT = Path(__file__).resolve().parents[4]
MAPPING = ROOT / "config" / "wave2" / "fomc-2026-10-mapping-v1.json"
SECRET = "never-report-this-body-sentinel"


def _sender(kalshi_books, *, status=200, headers=None):
    mapping = load_controlled_mapping(MAPPING)
    calls = []

    async def sender(method, url, **kwargs):
        host = httpx.URL(url).host
        calls.append((method, host))
        index = sum(1 for _, h in calls if h == host) - 1
        if host == "clob.polymarket.com":
            body = [
                {
                    "market": cond,
                    "asset_id": token,
                    "timestamp": str(1791711000000 + 1000 * index),
                    "hash": f"h{index // 2}",
                    "bids": [{"price": "0.40", "size": "5"}],
                    "asks": [{"price": "0.42", "size": "5"}],
                    "note": SECRET,
                }
                for cond, yes, no in mapping.instruments("polymarket")
                for token in (yes, no)
            ]
        else:
            body = {"orderbook_fp": kalshi_books[min(index, len(kalshi_books) - 1)]}
        return httpx.Response(
            status,
            request=httpx.Request(method, url),
            content=json.dumps(body).encode(),
            headers=headers or {},
        )

    return sender, calls


async def _no_sleep(_seconds):
    return None


@pytest.mark.asyncio
async def test_each_cycle_is_one_polymarket_batch_and_one_kalshi_book():
    books = [
        {"yes_dollars": [["0.84", "10"]], "no_dollars": [["0.15", "9"]]},
        {"yes_dollars": [["0.84", "10"]], "no_dollars": [["0.15", "9"]]},
        {"yes_dollars": [["0.85", "10"]], "no_dollars": [["0.15", "9"]]},
        {"yes_dollars": [], "no_dollars": []},
    ]
    sender, calls = _sender(books)
    report = await run_measurement(
        mapping_path=MAPPING,
        kalshi_ticker="KXFEDDECISION-26OCT-H0",
        cycles=4,
        interval_seconds=0,
        sender=sender,
        sleep=_no_sleep,
    )
    assert calls == [("POST", "clob.polymarket.com"), ("GET", "external-api.kalshi.com")] * 4
    assert report["scope"]["requests_made"] == 8
    assert report["scope"]["odds_api_calls"] == 0
    kalshi = report["providers"]["kalshi"]
    assert kalshi["outcomes"] == {"empty_order_book": 1, "http_ok": 3}
    assert kalshi["empty_book_responses"] == 1
    assert kalshi["rate_limit_headers"]["x-ratelimit-remaining"] == ["not_offered"]
    assert report["content_change"]["kalshi:KXFEDDECISION-26OCT-H0"]["changes"] == 1
    poly = report["providers"]["polymarket"]
    assert poly["incomplete_market_observations"] == 0
    first = report["requests"][0]
    assert first["quote_availability"]["complete_binary_markets"] == 3
    assert report["requests"][1]["provider_timestamps"] == "not_offered"
    assert SECRET not in json.dumps(report)


@pytest.mark.asyncio
async def test_rate_limit_headers_are_recorded_only_when_offered_and_429_stops():
    sender, calls = _sender(
        [{"yes_dollars": [["0.5", "1"]], "no_dollars": [["0.4", "1"]]}],
        status=429,
        headers={"retry-after": "30"},
    )
    report = await run_measurement(
        mapping_path=MAPPING,
        kalshi_ticker="KXFEDDECISION-26OCT-H0",
        cycles=10,
        interval_seconds=0,
        sender=sender,
        sleep=_no_sleep,
    )
    assert len(calls) == 2
    assert "429" in report["scope"]["stop_reason"]
    assert report["requests"][0]["rate_limit_headers"]["retry-after"] == "30"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"cycles": 61}, "cycles"),
        ({"cycles": 0}, "cycles"),
        ({"kalshi_ticker": "KXFEDDECISION-26OCT-C26"}, "not an approved"),
    ],
)
async def test_scope_and_ceilings_are_validated_before_any_request(kwargs, message):
    async def sender(*args, **kw):
        raise AssertionError("must validate before network request")

    arguments = {"kalshi_ticker": "KXFEDDECISION-26OCT-H0", "cycles": 2, **kwargs}
    with pytest.raises(ValueError, match=message):
        await run_measurement(
            mapping_path=MAPPING, interval_seconds=0, sender=sender, sleep=_no_sleep, **arguments
        )


@pytest.mark.asyncio
async def test_live_interval_below_thirty_seconds_is_refused():
    with pytest.raises(ValueError, match="30 s"):
        await run_measurement(
            mapping_path=MAPPING,
            kalshi_ticker="KXFEDDECISION-26OCT-H0",
            cycles=2,
            interval_seconds=5,
        )


def test_maximum_plan_fits_the_b11_budget():
    assert 60 * 2 == MEASURE_MAX_REQUESTS


def test_report_is_written_once_and_read_only(tmp_path):
    path = tmp_path / "g1-measure.json"
    digest = write_immutable_report(path, {"a": 1})
    assert len(digest) == 64
    assert not os.access(path, os.W_OK)
    with pytest.raises(SystemExit, match="already exists"):
        write_immutable_report(path, {"a": 2})


def test_cli_requires_execute(tmp_path):
    with pytest.raises(SystemExit, match="--execute"):
        main(
            [
                "--g1-measure",
                "--mapping",
                str(MAPPING),
                "--kalshi-ticker",
                "KXFEDDECISION-26OCT-H0",
                "--report",
                str(tmp_path / "r.json"),
            ]
        )


def test_approved_mapping_artefact_is_valid_and_exact_pairs_only():
    mapping = load_controlled_mapping(MAPPING)
    assert mapping.mapping_version == 1
    assert sorted(t for (t,) in mapping.instruments("kalshi")) == [
        "KXFEDDECISION-26OCT-C25",
        "KXFEDDECISION-26OCT-H0",
        "KXFEDDECISION-26OCT-H25",
    ]
    assert len(mapping.instruments("polymarket")) == 3


@pytest.mark.parametrize(
    "mutate",
    [
        lambda d: d.update(status="proposed"),
        lambda d: d["provider_markets"].pop(),
        lambda d: d["provider_markets"][0]["outcome_map"].pop(),
        lambda d: d["provider_markets"].append(dict(d["provider_markets"][0])),
    ],
    ids=["unapproved", "one-venue-event", "one-sided-map", "duplicate-market"],
)
def test_invalid_mapping_artefacts_are_refused(tmp_path, mutate):
    document = json.loads(MAPPING.read_text(encoding="utf-8"))
    mutate(document)
    path = tmp_path / "mapping.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    with pytest.raises(MappingArtefactError):
        load_controlled_mapping(path)
