"""Read-only preflight and status for the approval-gated live demonstration (WAVE-04-DEMO-SCRIPT.md).

    python -m app.explain.live_preflight            # before: every prerequisite, PASS or FAIL
    python -m app.explain.live_preflight --status   # during/after: live jobs, attempts, ledgers

It reads the configured database target through the application's own settings and prints only its
host, port and database name — never a user, password or key. Every statement is a SELECT in a
read-only session; nothing here writes, queues, sends or calls a provider. Exit 1 if any
prerequisite fails, so the runbook stops before the first public call.
"""

from __future__ import annotations

import argparse
import json
from collections.abc import Sequence
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlsplit

import psycopg

from app.core.config import Settings, load_settings
from app.explain.budget import SYSTEM_ACCOUNT_BUDGET_REF, SYSTEM_BUDGET_REF
from app.explain.canonical import UPPER_BOUND_TOKENIZER
from app.explain.first_party import POLICY_PATH
from app.ingest.live_policy import canonical_sha256

APPROVED_THRESHOLD = Decimal("0.01")  # live-policy-v2, owner decision 13 Oct 2026 (rev 2.13 row 9)
APPROVED_FRESHNESS = Decimal(70)


def _ref_reproducible(policy_path: Path) -> bool:
    """The file's threshold_ref is the hash of its own body: an edited policy no longer matches."""
    policy = json.loads(policy_path.read_text(encoding="utf-8"))
    body = {k: v for k, v in policy.items() if k != "threshold_ref"}
    return policy.get("threshold_ref", "").endswith("@" + canonical_sha256(body)[:12])


def database_target(url: str) -> str:
    """host:port/database — the credentials in the URL are never part of it."""
    parts = urlsplit(url.replace("postgresql+psycopg://", "postgresql://", 1))
    return f"{parts.hostname}:{parts.port or 5432}/{parts.path.lstrip('/')}"


def _connect(settings: Settings) -> psycopg.Connection:
    url = settings.database_url.replace("postgresql+psycopg://", "postgresql://", 1)
    conn = psycopg.connect(url, autocommit=True, connect_timeout=5)
    conn.execute("SET default_transaction_read_only = on")
    return conn


def prerequisites(
    conn: psycopg.Connection, settings: Settings, policy_path: Path = POLICY_PATH
) -> list[tuple[str, bool, str]]:
    """(check, passed, detail) for everything the live run needs before its first public call."""
    policy = json.loads(policy_path.read_text(encoding="utf-8"))["values"]
    threshold = Decimal(str(policy["detector_threshold"]))
    freshness = Decimal(str(policy["freshness_seconds"]))
    checks = [
        ("environment is development", settings.environment == "development", settings.environment),
        (
            "one explanation job at a time",
            settings.llm_max_concurrency == 1,
            f"EDGEWISE_LLM_MAX_CONCURRENCY={settings.llm_max_concurrency}",
        ),
        (
            "detector threshold is the approved policy's",
            threshold == APPROVED_THRESHOLD and _ref_reproducible(policy_path),
            f"{threshold} in {policy_path.name}",
        ),
        ("freshness reference unchanged", freshness == APPROVED_FRESHNESS, f"{freshness} s"),
        (
            "tokenizer reference set",
            settings.llm_tokenizer_ref == UPPER_BOUND_TOKENIZER,
            str(settings.llm_tokenizer_ref),
        ),
        ("payload store configured", bool(settings.blob_uri), "EDGEWISE_BLOB_URI"),
        ("provider key configured", settings.groq_api_key is not None, "value never shown"),
    ]
    price = conn.execute(
        "SELECT source FROM llm_prices WHERE price_ref = %s AND provider = %s AND model_id = %s",
        (settings.llm_price_ref, settings.llm_provider, settings.llm_model),
    ).fetchone()
    checks.append(
        (
            "a recorded, non-placeholder price",
            price is not None and "placeholder" not in price[0].lower(),
            str(settings.llm_price_ref),
        )
    )
    ledgers = {
        ref: (cap, calls)
        for ref, cap, calls in conn.execute(
            "SELECT budget_ref, cap_cents, daily_calls_cap FROM budget_ledger "
            "WHERE budget_ref IN (%s, %s)",
            (SYSTEM_BUDGET_REF, SYSTEM_ACCOUNT_BUDGET_REF),
        ).fetchall()
    }
    for ref in (SYSTEM_BUDGET_REF, SYSTEM_ACCOUNT_BUDGET_REF):
        cap = ledgers.get(ref)
        checks.append(
            (
                f"ledger {ref} configured by the operator",
                cap is not None,
                "absent" if cap is None else f"cap {cap[0]} cents, {cap[1]} calls/day",
            )
        )
    analyst = conn.execute("SELECT count(*) FROM analysts WHERE analyst_kind = 'system'").fetchone()
    checks.append(("the system analyst exists", analyst[0] == 1, f"{analyst[0]} row(s)"))
    return checks


def status(conn: psycopg.Connection) -> dict:
    """Figures only: live job states, provider attempts, outcomes, ledger totals."""
    return {
        "live_jobs": dict(
            conn.execute(
                "SELECT state, count(*) FROM explanation_jobs WHERE run_id IS NULL "
                "GROUP BY state ORDER BY state"
            ).fetchall()
        ),
        "live_defer_reasons": dict(
            conn.execute(
                "SELECT defer_reason, count(*) FROM explanation_jobs WHERE run_id IS NULL "
                "AND state = 'deferred' GROUP BY defer_reason ORDER BY defer_reason"
            ).fetchall()
        ),
        "live_provider_attempts": conn.execute(
            "SELECT count(*) FROM explanation_attempts a JOIN explanation_jobs j ON j.id = a.job_id "
            "WHERE j.run_id IS NULL"
        ).fetchone()[0],
        "live_attempt_outcomes": dict(
            conn.execute(
                "SELECT r.outcome, count(*) FROM explanation_attempt_results r "
                "JOIN explanation_jobs j ON j.id = r.job_id WHERE j.run_id IS NULL "
                "GROUP BY r.outcome ORDER BY r.outcome"
            ).fetchall()
        ),
        "live_classifications": dict(
            conn.execute(
                "SELECT e.classification, count(*) FROM explanations e "
                "JOIN explanation_jobs j ON j.id = e.job_id WHERE j.run_id IS NULL "
                "GROUP BY e.classification ORDER BY e.classification"
            ).fetchall()
        ),
        "ledgers": {
            ref: {"reserved_cents": str(reserved), "spent_cents": str(spent), "fault": fault}
            for ref, reserved, spent, fault in conn.execute(
                "SELECT budget_ref, reserved_cents, spent_cents, fault_state FROM budget_ledger "
                "WHERE budget_ref IN (%s, %s) ORDER BY budget_ref",
                (SYSTEM_BUDGET_REF, SYSTEM_ACCOUNT_BUDGET_REF),
            ).fetchall()
        },
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--status", action="store_true", help="live job and ledger figures only")
    args = parser.parse_args(argv)
    settings = load_settings()
    if not settings.database_url:
        print("FAIL  EDGEWISE_DATABASE_URL is not configured")
        return 1
    print(f"database target: {database_target(settings.database_url)} (credentials not shown)")
    with _connect(settings) as conn:
        if args.status:
            print(json.dumps(status(conn), indent=2))
            return 0
        checks = prerequisites(conn, settings)
    for name, passed, detail in checks:
        print(f"{'PASS' if passed else 'FAIL'}  {name}: {detail}")
    return 0 if all(passed for _, passed, _ in checks) else 1


if __name__ == "__main__":
    raise SystemExit(main())
