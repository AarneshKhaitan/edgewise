"""Candidate discovery is bounded, redacted and never an automatic mapping."""

import json

import httpx
import pytest

from app.ingest.g1_discovery import compare_candidates, main, run_candidate_discovery


@pytest.mark.asyncio
async def test_discovery_samples_two_public_venues_without_odds_api_or_raw_bodies():
    secret_sentinel = "never-report-this-synthetic-value"
    calls = []

    async def sender(method, url, **kwargs):
        calls.append((httpx.URL(url).host, httpx.URL(url).path))
        host = httpx.URL(url).host
        if host == "gamma-api.polymarket.com":
            body = json.dumps(
                [
                    {
                        "id": "public-pm-market",
                        "conditionId": "public-pm-condition",
                        "eventId": "public-shared-event",
                        "question": "Will Home defeat Away?",
                        "description": "Resolves when Home beats Away in regulation.",
                        "outcomes": '["Home", "Away"]',
                        "clobTokenIds": '["public-token-home", "public-token-away"]',
                        "outcomePrices": '["0.54", "0.46"]',
                    }
                ]
            ).encode()
        elif host == "clob.polymarket.com":
            body = b'{"market":"public-pm-condition","asset_id":"public-token-home","timestamp":1791711000000,"bids":[{"price":"0.53","size":"12"}],"asks":[{"price":"0.55","size":"8"}],"lastTradePrice":"0.54"}'
        elif host == "external-api.kalshi.com" and url.endswith("/markets"):
            body = b'{"markets":[{"ticker":"PUBLIC-KX-HA","event_ticker":"PUBLIC-KX-EVENT","title":"Home vs Away","rules_primary":"Resolves when Home defeats Away in regulation."}]}'
        else:
            body = b'{"orderbook_fp":{"yes_dollars":[["0.52","20"]],"no_dollars":[["0.46","18"]]}}'
        return httpx.Response(
            200,
            request=httpx.Request(method, url, params=kwargs.get("params")),
            content=body,
            headers={"x-ratelimit-remaining": "99"},
        )

    report = await run_candidate_discovery(ceiling=4, candidates_per_provider=1, sender=sender)
    assert len(calls) == 4
    assert report["scope"]["attempts_consumed"] == 4
    assert report["scope"]["odds_api_calls"] == 0
    assert report["candidate_counts"] == {"polymarket": 1, "kalshi": 1}
    assert report["candidate_overlap"]["automatic_mapping"] is False
    assert report["candidate_overlap"]["exact_matches"] == []
    assert len(report["candidate_overlap"]["possible_matches_needing_human_review"]) == 1
    pm_candidate = report["candidates"]["polymarket"][0]
    assert pm_candidate["provider_event_ids"] == ["public-shared-event"]
    assert pm_candidate["settlement_wording"] == ["Resolves when Home beats Away in regulation."]
    assert pm_candidate["orderbook_sample"]["provider_timestamp"] == "2026-10-11T09:30:00Z"
    assert pm_candidate["orderbook_sample"]["quotes"][0]["bid"] == "0.53"
    assert pm_candidate["orderbook_sample"]["quotes"][0]["ask"] == "0.55"
    assert "the-odds-api" not in {host for host, _ in calls}
    rendered = json.dumps(report)
    assert secret_sentinel not in rendered
    assert all("body" not in request for request in report["request_evidence"])


def test_comparison_distinguishes_exact_possible_and_unmatched_without_mapping():
    pm = [
        {"provider_market_id": "pm-exact", "title": "Will Home win?", "outcome_names": ["Home"]},
        {
            "provider_market_id": "pm-possible",
            "title": "Home defeats Away",
            "outcome_names": ["Home", "Away"],
        },
        {
            "provider_market_id": "pm-unmatched",
            "title": "Will rain occur?",
            "outcome_names": ["Yes", "No"],
        },
    ]
    kalshi = [
        {
            "provider_market_id": "ks-exact",
            "title": "  WILL HOME   WIN? ",
            "outcome_names": ["Home"],
        },
        {
            "provider_market_id": "ks-possible",
            "title": "Home vs Away result",
            "outcome_names": ["Home", "Away"],
        },
        {
            "provider_market_id": "ks-unmatched",
            "title": "Temperature above threshold",
            "outcome_names": ["Yes", "No"],
        },
    ]

    result = compare_candidates(pm, kalshi)

    assert [
        (row["polymarket_market_id"], row["kalshi_market_id"]) for row in result["exact_matches"]
    ] == [("pm-exact", "ks-exact")]
    assert result["possible_matches_needing_human_review"]
    assert result["no_match_cases"]
    assert result["automatic_mapping"] is False
    assert all(row.get("automatic_mapping") is False for row in result["exact_matches"])


@pytest.mark.asyncio
async def test_discovery_attempt_ceiling_validation_precedes_any_request():
    async def sender(*args, **kwargs):
        raise AssertionError("must validate before network request")

    with pytest.raises(ValueError, match="cover both discovery"):
        await run_candidate_discovery(ceiling=4, candidates_per_provider=2, sender=sender)


def test_discovery_cli_requires_explicit_execute_and_preserves_prior_report(tmp_path):
    with pytest.raises(SystemExit, match="--execute"):
        main(
            [
                "--g1-discovery",
                "--max-attempts",
                "4",
                "--candidates",
                "1",
                "--report",
                str(tmp_path / "report.json"),
            ]
        )

    report_path = tmp_path / "report.json"
    report_path.write_text("prior report", encoding="utf-8")
    with pytest.raises(SystemExit, match="already exists"):
        main(
            [
                "--g1-discovery",
                "--execute",
                "--max-attempts",
                "4",
                "--candidates",
                "1",
                "--report",
                str(report_path),
            ]
        )
    assert report_path.read_text(encoding="utf-8") == "prior report"
