"""The third-venue spike is bounded, allow-listed, honest about refusals and stores no bodies."""

import json

import httpx
import pytest

from app.ingest.g3_third_venue import MAX_REQUESTS, USER_AGENT, main, run_spike

pytestmark = pytest.mark.req("SCAL-01", "PERF-02", level="foundation")
SECRET = "never-store-this-body-sentinel"


class _Sender:
    def __init__(self, responses):
        self.responses, self.calls = responses, []

    def get(self, url, params=None, headers=None):
        self.calls.append((httpx.URL(url).host, headers["User-Agent"]))
        status, body = self.responses[httpx.URL(url).host]
        return httpx.Response(
            status, request=httpx.Request("GET", url), content=json.dumps(body).encode()
        )


def test_spike_lists_fomc_candidates_for_review_and_stores_no_body():
    sender = _Sender(
        {
            "www.predictit.org": (
                200,
                {
                    "markets": [
                        {
                            "id": 1,
                            "name": "Fed decision in October 2026?",
                            "status": "Open",
                            "note": SECRET,
                            "contracts": [{"id": 9, "name": "No change", "lastTradePrice": 0.8}],
                        },
                        {"id": 2, "name": "Who wins the election?", "contracts": []},
                    ]
                },
            ),
            "api.manifold.markets": (
                200,
                [
                    {
                        "id": "m",
                        "question": "Will the Fed cut 25bps in October 2026?",
                        "token": "MANA",
                    }
                ],
            ),
        }
    )
    report = run_spike(sender=sender)
    assert report["requests_made"] == len(sender.calls) == 2 <= MAX_REQUESTS
    assert {ua for _, ua in sender.calls} == {USER_AGENT}  # honest identification
    pi = report["fomc_candidates"]["predictit"]
    assert [m["market_id"] for m in pi] == [1]
    assert pi[0]["contracts"][0]["parsed_bracket"] == {
        "direction": "hold",
        "bps": 0,
        "bound": "exactly",
    }
    assert report["fomc_candidates"]["manifold"][0]["token"] == "MANA"
    assert SECRET not in json.dumps(report)


def test_a_refusal_is_recorded_not_worked_around():
    sender = _Sender({"www.predictit.org": (403, {}), "api.manifold.markets": (200, [])})
    report = run_spike(sender=sender)
    assert report["request_evidence"][0]["outcome"] == "refused"
    assert report["fomc_candidates"]["predictit"] is None
    assert len(sender.calls) == 2  # no retry, no second identity


def test_cli_requires_explicit_execute(tmp_path):
    with pytest.raises(SystemExit, match="--execute"):
        main(["--g3-third-venue", "--report", str(tmp_path / "r.json")])


def test_single_market_detail_is_one_bounded_read_with_brackets_parsed():
    from app.ingest.g3_third_venue import market_detail

    body = {
        "question": "Fed decision in October?",
        "token": "MANA",
        "outcomeType": "MULTIPLE_CHOICE",
        "textDescription": "Resolves on the FOMC statement.",
        "answers": [
            {"text": "No change", "probability": 0.8},
            {"text": "Increase (25 bps or more)", "probability": 0.2},
        ],
    }
    sender = _Sender({"api.manifold.markets": (200, body)})
    report = market_detail("hII6EUzNlU", sender=sender)
    assert len(sender.calls) == 1
    assert [a["parsed_bracket"] for a in report["answers"]] == [
        {"direction": "hold", "bps": 0, "bound": "exactly"},
        {"direction": "hike", "bps": 25, "bound": "at_least"},
    ]
    with pytest.raises(ValueError):
        market_detail("../../x", sender=sender)
