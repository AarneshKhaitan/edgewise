"""The live demonstration's read-only preflight (WAVE-04-DEMO-SCRIPT.md, revision 2.13).

It names the configured database without its credentials, fails closed on every missing
prerequisite, passes once the operator has configured them, and never writes. No provider is
called and no real key exists here.
"""

from __future__ import annotations

import psycopg
import pytest

from app.core.config import Settings
from app.explain import live_preflight
from app.explain.budget import configure_budgets, record_price
from app.explain.canonical import UPPER_BOUND_TOKENIZER

pytestmark = [pytest.mark.requires_services, pytest.mark.req("RES-01", level="foundation")]


def _settings(url: str, tmp_path, **over) -> Settings:
    base = {
        "_env_file": None,
        "environment": "development",
        "database_url": url,
        "redis_url": "redis://unused:6379/0",
        "blob_uri": (tmp_path / "p").as_uri(),
        "llm_price_ref": "groq-preflight-p1",
        "llm_tokenizer_ref": UPPER_BOUND_TOKENIZER,
        "GROQ_API_KEY": "not-a-real-key",
    }
    return Settings(**(base | over))


def test_the_target_never_carries_credentials():
    target = live_preflight.database_target(
        "postgresql+psycopg://someone:s3cret-pass@db.internal:6543/demo_wave4"
    )
    assert target == "db.internal:6543/demo_wave4"
    assert "s3cret" not in target and "someone" not in target


def test_prerequisites_fail_closed_then_pass_once_configured(fresh_db, tmp_path):
    settings = _settings(fresh_db, tmp_path)
    with psycopg.connect(fresh_db, autocommit=True) as conn:
        failed = {n for n, ok, _ in live_preflight.prerequisites(conn, settings) if not ok}
        assert failed == {
            "a recorded, non-placeholder price",
            "ledger system configured by the operator",
            "ledger account:system configured by the operator",
        }
        configure_budgets(conn, cap_cents=10, daily_calls=2)
        record_price(
            conn,
            price_ref="groq-preflight-p1",
            provider="groq",
            model_id="openai/gpt-oss-120b",
            input_cents_per_mtok=15,
            output_cents_per_mtok=60,
            source="a recorded rate for this test",
        )
        checks = live_preflight.prerequisites(conn, settings)
    assert all(ok for _, ok, _ in checks), [c for c in checks if not c[1]]
    assert all("not-a-real-key" not in detail for _, _, detail in checks)


@pytest.mark.parametrize(
    ("over", "failing"),
    [
        ({"llm_max_concurrency": 2}, "one explanation job at a time"),
        ({"GROQ_API_KEY": None}, "provider key configured"),
        ({"environment": "production"}, "environment is development"),
    ],
)
def test_each_unsafe_setting_fails(fresh_db, tmp_path, over, failing):
    with psycopg.connect(fresh_db, autocommit=True) as conn:
        failed = {
            n
            for n, ok, _ in live_preflight.prerequisites(
                conn, _settings(fresh_db, tmp_path, **over)
            )
            if not ok
        }
    assert failing in failed


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ('"detector_threshold": "0.01"', '"detector_threshold": "0.005"'),  # lowered further
        ('"detector_threshold": "0.01"', '"detector_threshold": "0.05"'),  # back to v1's value
        ('"freshness_seconds": 70,', '"freshness_seconds": 71,'),  # any other edit to the body
    ],
)
def test_a_threshold_other_than_v2_or_an_edited_policy_fails(fresh_db, tmp_path, old, new):
    approved = live_preflight.POLICY_PATH.read_text(encoding="utf-8")
    assert live_preflight.POLICY_PATH.name == "live-policy-v2.json" and old in approved
    policy = tmp_path / "live-policy-v2.json"
    policy.write_text(approved.replace(old, new, 1), encoding="utf-8")
    with psycopg.connect(fresh_db, autocommit=True) as conn:
        checks = {
            n: ok
            for n, ok, _ in live_preflight.prerequisites(
                conn, _settings(fresh_db, tmp_path), policy
            )
        }
    # a wrong threshold fails on value; any edit at all fails because threshold_ref no longer
    # hashes the body
    assert checks["detector threshold is the approved policy's"] is False


def test_the_command_prints_no_credentials_and_cannot_write(
    fresh_db, tmp_path, monkeypatch, capsys
):
    settings = _settings(fresh_db, tmp_path)
    monkeypatch.setattr(live_preflight, "load_settings", lambda: settings)
    assert live_preflight.main([]) == 1  # nothing configured: the runbook stops here
    assert live_preflight.main(["--status"]) == 0
    out = capsys.readouterr().out
    assert "database target: 127.0.0.1:5432/" in out
    assert "edgewise_local_dev" not in out and "postgres:" not in out
    assert "not-a-real-key" not in out
    with (
        live_preflight._connect(settings) as conn,
        pytest.raises(psycopg.errors.ReadOnlySqlTransaction),
    ):
        conn.execute(
            "INSERT INTO budget_ledger (budget_ref, scope, cap_cents, daily_calls_cap, "
            "updated_at) VALUES ('x', 'system', 1, 1, now())"
        )
