"""The G5a command is opt-in, fail-closed and bounded (WAVE-04-ACCEPTANCE §3.1a, A-9, A-10).

Every test here uses a fake provider and a fake clock. The command's own refusal paths run before
any connection or call; the bounded run is exercised end to end against a fresh database.
"""

from __future__ import annotations

import json
from pathlib import Path

import psycopg
import pytest

from app.core.config import Settings
from app.explain import canonical
from app.explain.budget import record_price
from app.explain.client import ProviderResponse
from app.explain.g5a import (
    DEFAULT_EVIDENCE,
    MAX_CASES,
    G5aRefused,
    PacedClient,
    check_price,
    load_evidence,
    main,
    preflight,
    run_g5a,
)
from app.ingest.payload_store import PayloadStore
from tests.support import explain as x
from tests.support.explain_fakes import FakeClient, attribution, completion, ok

pytestmark = pytest.mark.req("RES-01", "VAL-03", level="foundation")


def _settings(db: str = "postgresql://unused", **over) -> Settings:
    values = {
        "_env_file": None,
        "environment": "development",
        "database_url": db,
        "blob_uri": "unused",
        "llm_enabled": True,
        "budget_cents_total": 1000,
        "llm_price_ref": "groq-gpt-oss-120b-2026-10-13",
        "llm_tokenizer_ref": canonical.UPPER_BOUND_TOKENIZER,
        "GROQ_API_KEY": "not-a-real-key",
        **over,
    }
    return Settings(**values)


class FakeClock:
    def __init__(self):
        self.now, self.slept = 0.0, []

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.now += seconds


# --- refusals before any connection or call -------------------------------------------------------------


def test_g5a_refuses_without_execute(tmp_path):
    with pytest.raises(G5aRefused, match="pass --execute"):
        main(["--episode", "1:1", "--report", str(tmp_path / "r.json")])


@pytest.mark.parametrize(
    ("over", "episodes", "message"),
    [
        ({"llm_enabled": False, "GROQ_API_KEY": None}, [(1, 1)], "EDGEWISE_LLM_ENABLED is false"),
        ({"environment": "production", "redis_url": "redis://x"}, [(1, 1)], "development database"),
        ({"llm_tokenizer_ref": "other"}, [(1, 1)], "TOKENIZER_REF"),
        ({}, [(i, 1) for i in range(MAX_CASES + 1)], "bounded"),
        ({}, [], "bounded"),
    ],
)
def test_preflight_fails_closed(tmp_path, over, episodes, message):
    with pytest.raises(G5aRefused, match=message):
        preflight(_settings(**over), episodes=episodes, report=tmp_path / "r.json")


def test_preflight_refuses_an_existing_report(tmp_path):
    report = tmp_path / "r.json"
    report.write_text("{}")
    with pytest.raises(G5aRefused, match="exists"):
        preflight(_settings(), episodes=[(1, 1)], report=report)


def test_the_shipped_evidence_is_synthetic_development_data_not_held_out(tmp_path):
    evidence = load_evidence(DEFAULT_EVIDENCE)
    assert evidence.dataset == "g5a-dev-fixtures-v1" and len(evidence.candidates) == 3
    assert all(b"SYNTHETIC FIXTURE" in c.body for c in evidence.candidates)
    held = tmp_path / "held.json"
    held.write_text(json.dumps({**json.loads(DEFAULT_EVIDENCE.read_text()), "held_out": True}))
    with pytest.raises(G5aRefused, match="held_out"):
        load_evidence(held)


def test_the_pacer_spaces_calls_and_stops_at_its_cap():
    clock = FakeClock()
    inner = FakeClient([ok(b"a"), ok(b"b")])
    paced = PacedClient(inner, pace=65, max_calls=2, clock=clock)
    paced.complete(b"x")
    paced.complete(b"x")
    beyond = paced.complete(b"x")
    assert clock.slept == [65] and len(inner.calls) == 2
    assert beyond == ProviderResponse(None, None, 0, "provider_error")


# --- against a database, with a fake provider ------------------------------------------------------------


@pytest.mark.requires_services
def test_a_price_row_is_required_and_a_placeholder_is_refused(fresh_db):
    settings = _settings(fresh_db)
    with psycopg.connect(fresh_db, autocommit=True) as conn:
        with pytest.raises(G5aRefused, match="no llm_prices row"):
            check_price(conn, settings)
        record_price(
            conn,
            price_ref=settings.llm_price_ref,
            provider="groq",
            model_id="openai/gpt-oss-120b",
            input_cents_per_mtok=15,
            output_cents_per_mtok=75,
            source="placeholder rates",
        )
        with pytest.raises(G5aRefused, match="placeholder"):
            check_price(conn, settings)


@pytest.mark.requires_services
def test_a10_a_bounded_run_settles_every_attempt_and_reports_figures_only(fresh_db, tmp_path):
    settings = _settings(fresh_db)
    clock = FakeClock()
    with psycopg.connect(fresh_db, autocommit=True) as conn:
        record_price(
            conn,
            price_ref=settings.llm_price_ref,
            provider="groq",
            model_id="openai/gpt-oss-120b",
            input_cents_per_mtok=15,
            output_cents_per_mtok=60,
            source="https://console.groq.com/docs/model/openai/gpt-oss-120b",
        )
        episodes = [x.episode_revision(conn) for _ in range(2)]
        narrative = "Fixture narrative grounded in the cited items."
        client = FakeClient()

        def respond(_body: bytes) -> None:
            ids = [r[0] for r in conn.execute("SELECT id FROM evidence_items ORDER BY id LIMIT 1")]
            client.responses.append(ok(completion(attribution(ids))))

        client.on_call = respond
        report = run_g5a(
            conn=conn,
            store=PayloadStore(tmp_path / "p"),
            client=client,
            settings=settings,
            evidence=load_evidence(DEFAULT_EVIDENCE),
            episodes=episodes,
            clock=clock,
        )
        settled = conn.execute(
            "SELECT count(*) FROM budget_reservation_settlements WHERE disposition = 'settled'"
        ).fetchone()[0]
    assert [c["state"] for c in report["cases"]] == ["done", "done"]
    assert report["provider_calls"] == 2 and settled == 2 and clock.slept == [65.0]
    assert report["held_out"] is False and report["evidence_dataset"] == "g5a-dev-fixtures-v1"
    assert all(
        a["provider_reported_cents"] == "0.0810" for c in report["cases"] for a in c["attempts"]
    )
    text = json.dumps(report)
    assert (
        narrative not in text and "SYNTHETIC FIXTURE" not in text and "not-a-real-key" not in text
    )
    assert Path(DEFAULT_EVIDENCE).exists()
