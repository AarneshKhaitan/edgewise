"""Manual G1 probe stays opt-in, mocked in tests, and redacted in its report."""

import json

import httpx
import pytest

from app.core.config import Settings
from app.ingest.g1_probe import PROBE_HARD_CEILING, main, run_probe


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
    assert report["requests"][-1]["observed"]["source_timestamps"] == ["2026-10-11T11:45:00Z"]
    assert report["requests"][-1]["headers"]["x-requests-used"] == "1"
    assert report["candidate_overlap"]["participant_names"] == ["Away", "Home"]
    encoded = json.dumps(report)
    assert secret_sentinel not in encoded
    assert "apiKey" not in encoded
    assert "Home wins the scheduled match" in encoded
    assert all("body" not in request for request in report["requests"])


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
