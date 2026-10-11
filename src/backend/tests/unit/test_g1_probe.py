"""Manual G1 probe stays opt-in, mocked in tests, and redacted in its report."""

import json

import httpx
import pytest

from app.core.config import Settings
from app.ingest.g1_probe import (
    PROBE_HARD_CEILING,
    _request_evidence_metadata,
    main,
    run_probe,
)
from app.ingest.protocol import RequestSpec
from app.ingest.providers import OddsApiAdapter


@pytest.mark.asyncio
async def test_probe_uses_five_mocked_reads_and_reports_only_redacted_metadata():
    secret_sentinel = "test-only-credential-do-not-report"
    calls = []

    async def sender(method, url, **kwargs):
        params = kwargs["params"]
        calls.append((url, params))
        if "gamma-api.polymarket.com" in url:
            body = json.dumps(
                [
                    {
                        "id": "pm-market",
                        "conditionId": "pm-condition",
                        "eventId": "pm-event",
                        "question": "Will Home win?",
                        "description": "Home wins the match.",
                        "outcomes": '["Home", "Away"]',
                        "clobTokenIds": '["pm-yes", "pm-no"]',
                        "outcomePrices": '["0.55", "0.45"]',
                    }
                ]
            ).encode()
        elif "clob.polymarket.com" in url:
            body = b'{"market":"pm-condition","asset_id":"pm-yes","timestamp":1791711000000,"bids":[{"price":"0.54","size":"12"}],"asks":[{"price":"0.56","size":"8"}],"lastTradePrice":"0.55"}'
        elif "external-api.kalshi.com" in url and "/orderbook" not in url:
            body = b'{"markets":[{"ticker":"KXHOME","event_ticker":"KXSPORTS","title":"Home vs Away","rules_primary":"Home wins the scheduled match."}]}'
        elif "external-api.kalshi.com" in url:
            body = b'{"orderbook_fp":{"yes_dollars":[["0.53","20"]],"no_dollars":[["0.45","18"]]}}'
        else:
            assert params["apiKey"] == secret_sentinel
            body = b'[{"id":"odds-event","sport_key":"soccer_epl","commence_time":"2026-10-11T12:00:00Z","home_team":"Home","away_team":"Away","bookmakers":[{"key":"book-a","title":"Book A","last_update":"2026-10-11T11:45:00Z","markets":[{"key":"h2h","outcomes":[{"name":"Home","price":1.9},{"name":"Away","price":2.0}]}]}]}]'
        return httpx.Response(
            200,
            request=httpx.Request(method, url, params=params),
            content=body,
            headers={"x-requests-remaining": "49", "x-requests-used": "1", "x-requests-last": "1"},
        )

    settings = Settings(_env_file=None, odds_api_key=secret_sentinel)
    report = await run_probe(settings=settings, sport="soccer_epl", ceiling=5, sender=sender)
    assert len(calls) == 5
    assert report["scope"]["attempts_consumed"] == 5
    assert report["odds_api_credits_used"] == 1
    odds_record = next(row for row in report["requests"] if row["provider"] == "the-odds-api")
    assert odds_record["observed"]["source_timestamps"] == ["2026-10-11T11:45:00Z"]
    assert odds_record["headers"]["x-requests-used"] == "1"
    assert report["candidate_overlap"]["participant_names"] == ["Away", "Home"]
    encoded = json.dumps(report)
    assert secret_sentinel not in encoded
    assert "apiKey" not in encoded
    assert "Home wins the scheduled match" in encoded
    assert all("body" not in request for request in report["requests"])


@pytest.mark.asyncio
async def test_three_attempt_smoke_probe_reserves_one_read_per_provider():
    from pydantic import SecretStr

    settings = Settings(_env_file=None, odds_api_key=SecretStr("test-only"))
    called_hosts = []

    async def sender(method, url, **kwargs):
        called_hosts.append(httpx.URL(url).host)
        if "gamma-api" in url:
            body = b"[]"
        elif "kalshi" in url:
            body = b'{"markets":[]}'
        else:
            body = b"[]"
        return httpx.Response(200, request=httpx.Request(method, url), content=body)

    report = await run_probe(settings=settings, sport="soccer_epl", ceiling=3, sender=sender)
    assert report["scope"]["attempts_consumed"] == 3
    assert [row["provider"] for row in report["requests"]] == [
        "polymarket",
        "kalshi",
        "the-odds-api",
    ]
    assert called_hosts == [
        "gamma-api.polymarket.com",
        "external-api.kalshi.com",
        "api.the-odds-api.com",
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("first_status", "first_body", "expected"),
    [
        (429, b'{"error":"rate limit"}', "http_429"),
        (503, b'{"error":"unavailable"}', "http_5xx"),
        (200, b"not-json", "malformed_response"),
    ],
)
async def test_probe_classifies_http_and_malformed_failures(first_status, first_body, expected):
    settings = Settings(_env_file=None, odds_api_key="test-only")

    async def sender(method, url, **kwargs):
        status, body = (first_status, first_body) if "gamma-api" in url else (200, b"[]")
        return httpx.Response(status, request=httpx.Request(method, url), content=body)

    report = await run_probe(settings=settings, sport="soccer_epl", ceiling=3, sender=sender)
    result = report["requests"][0]
    assert result["outcome"] == expected
    assert result["error_category"] == expected
    assert "error" not in result


@pytest.mark.asyncio
async def test_probe_does_not_report_transport_exception_text_or_query_credentials():
    from pydantic import SecretStr

    secret = "credential-in-test-only"
    settings = Settings(_env_file=None, odds_api_key=SecretStr(secret))

    async def sender(*args, **kwargs):
        raise httpx.ConnectError("https://host/path?apiKey=" + secret)

    report = await run_probe(settings=settings, sport="soccer_epl", ceiling=3, sender=sender)
    rendered = json.dumps(report)
    assert "connect_failure" in rendered
    assert secret not in rendered
    assert "apiKey" not in rendered
    assert "?" not in rendered


def test_probe_metadata_allowlist_redacts_secret_bearing_request_spec():
    secret = "synthetic-key-never-report"
    adapter = OddsApiAdapter(sport="soccer_epl")
    request = RequestSpec(
        request_id="odds-current",
        kind="discovery",
        method="GET",
        url=f"https://api.the-odds-api.com/v4/sports/soccer_epl/odds?apiKey={secret}",
        headers={"Authorization": f"Bearer {secret}", "X-Private": secret},
        params={"regions": "us", "markets": "h2h", "apiKey": secret, "private": secret},
        context={"private": secret},
    )

    metadata = _request_evidence_metadata("the-odds-api", request, adapter)
    rendered = json.dumps(metadata)

    assert metadata["endpoint"] == "https://api.the-odds-api.com/v4/sports/soccer_epl/odds"
    assert metadata["request_parameters"] == {
        "sport": "soccer_epl",
        "region": "us",
        "market": "h2h",
        "odds_format": "decimal",
    }
    assert secret not in rendered
    assert "apiKey" not in rendered
    assert "Authorization" not in rendered


@pytest.mark.asyncio
async def test_probe_refuses_to_exceed_hard_ceiling_before_any_call():
    settings = Settings(_env_file=None, odds_api_key="test-only")
    calls = 0

    async def sender(*args, **kwargs):
        nonlocal calls
        calls += 1
        raise AssertionError("ceiling validation must precede network access")

    with pytest.raises(ValueError, match="hard max"):
        await run_probe(
            settings=settings, sport="soccer_epl", ceiling=PROBE_HARD_CEILING + 1, sender=sender
        )
    assert calls == 0


def test_cli_requires_explicit_execute_before_loading_settings_or_sending(tmp_path):
    with pytest.raises(SystemExit, match="--execute"):
        main(["--g1-probe", "--max-attempts", "5", "--report", str(tmp_path / "report.json")])


def test_cli_refuses_to_overwrite_an_existing_timestamped_report(tmp_path):
    report = tmp_path / "g1-probe-report-20261011T000000Z.json"
    report.write_text("previous evidence", encoding="utf-8")
    with pytest.raises(SystemExit, match="already exists"):
        main(
            [
                "--g1-probe",
                "--execute",
                "--max-attempts",
                "3",
                "--report",
                str(report),
            ]
        )
    assert report.read_text(encoding="utf-8") == "previous evidence"
