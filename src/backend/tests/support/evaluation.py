"""Builders for the Wave 4 evaluation layer (WAVE-04-ACCEPTANCE §7, §18).

`world` makes REAL detector output — discrepancies in a sealed session with a complete
derivation — so that runs are created through `create_backtest_run`, exactly as the API does.
Every identifier comes from RETURNING or a query, never from an assumed sequence value.
"""

from __future__ import annotations

import itertools
import json
from datetime import UTC, datetime
from decimal import Decimal

import psycopg

from app.detector.worker import DetectorConfig, consume_batch
from tests.integration.g3a.test_0010_detector import _backlog_history
from tests.support import explain as x
from tests.support.db import connect

_n = itertools.count(1)
T_EARLY = datetime(2026, 10, 9, 9, 0, tzinfo=UTC)
T_LATE = datetime(2026, 10, 9, 9, 30, tzinfo=UTC)


def discrepancies(url: str, times=(T_EARLY, T_LATE)) -> list[int]:
    """One qualifying discrepancy per time, each in its own sealed session and complete derivation."""
    found = []
    for at in times:
        quotes = [
            (0, Decimal(".70"), None, at),
            (1, Decimal(".50"), None, at),
        ]
        derivation, _ = _backlog_history(url, quotes)
        scope = consume_batch(url, DetectorConfig(f"eval-{next(_n)}", derivation, batch_size=10))[
            "scope_id"
        ]
        with connect(url, autocommit=True) as conn:
            conn.execute(
                "UPDATE session_derivations SET state = 'complete', settled_at = %s WHERE id = %s",
                (at, derivation),
            )
            found.append(
                conn.execute(
                    "SELECT id FROM discrepancies WHERE scope_id = %s ORDER BY seq LIMIT 1",
                    (scope,),
                ).fetchone()[0]
            )
    return found


def case(discrepancy: int, reference: str = "stale_pricing") -> dict:
    return {
        "discrepancy_id": str(discrepancy),
        "reference": reference,
        "rationale": "fixture label",
        "evidence_ref": f"fixture:{discrepancy}",
        "labelled_at": "2026-10-10T00:00:00Z",
        "case_version": "v1",
    }


def dataset(conn, analyst: int, cases: list[dict], *, freeze: bool = True) -> int:
    did = conn.execute(
        "SELECT create_eval_dataset(%s, %s, 'manual-label-v1', %s::jsonb)",
        (f"dataset-{next(_n)}", analyst, json.dumps(cases)),
    ).fetchone()[0]
    if freeze:
        conn.execute("SELECT freeze_eval_dataset(%s, %s)", (did, len(cases)))
    return did


def run(conn, analyst: int, dataset_id: int) -> int:
    return conn.execute(
        "SELECT create_backtest_run(%s, %s, NULL, 'cross-venue-range-v1', 't-ref', 'wave4-metrics-v1')",
        (analyst, dataset_id),
    ).fetchone()[0]


def lease(conn, run_id: int, ttl: str = "1 hour") -> str:
    conn.execute("SELECT start_backtest_run(%s)", (run_id,))
    return conn.execute(
        "SELECT acquire_run_lease(%s, 'test-worker', %s::interval)", (run_id, ttl)
    ).fetchone()[0]


def world(
    url: str, *, references=("stale_pricing", "liquidity_driven"), ttl: str = "1 hour"
) -> dict:
    """Two discrepancies, a frozen dataset over both, and a running, leased run."""
    ids = discrepancies(url)
    with connect(url, autocommit=True) as conn:
        x.money_world(conn)
        analyst = x.human(conn, privileged=True)
        conn.execute(
            "INSERT INTO budget_ledger (budget_ref, scope, account_id, cap_cents, daily_calls_cap, "
            "updated_at) VALUES (%s, 'account', %s, 1000, 25, now())",
            (f"acc-{analyst}", analyst),
        )
        did = dataset(conn, analyst, [case(i, r) for i, r in zip(ids, references, strict=True)])
        rid = run(conn, analyst, did)
        capability = lease(conn, rid, ttl)
    return {
        "discrepancies": ids,
        "analyst": analyst,
        "dataset": did,
        "run": rid,
        "capability": capability,
        "account_ref": f"acc-{analyst}",
    }


def case_job(conn, w: dict, case_key: str, *, capability: str | None = None) -> dict:
    """A run-scoped job for one case, bound at the case's own cutoff, and the case binding."""
    cap = capability or w["capability"]
    job = conn.execute(
        "SELECT create_run_explanation_job(%s, %s, %s, %s, %s, %s, %s, %s)",
        (
            w["run"],
            cap,
            case_key,
            x.SYSTEM_REF,
            w["account_ref"],
            x.REFS["prompt_ref"],
            x.REFS["model_ref"],
            x.REFS["schema_ref"],
        ),
    ).fetchone()[0]
    cutoff = conn.execute(
        "SELECT cutoff_at FROM explanation_jobs WHERE id = %s", (job,)
    ).fetchone()[0]
    item = x.evidence_item(conn, observed=(cutoff.replace(year=2000)).isoformat())[0]
    snap = x.snapshot(conn, [item], cutoff=cutoff.isoformat())
    pkt = x.packet(conn)
    conn.execute("SELECT bind_job_evidence(%s, %s, %s, %s)", (job, snap, pkt, cap))
    conn.execute("SELECT bind_case(%s, %s, %s, %s)", (w["run"], cap, case_key, job))
    return {"job": job, "snapshot": snap, "cutoff": cutoff, "item": item}


def count(conn: psycopg.Connection, table: str, where: str = "true", params=()) -> int:
    return conn.execute(f"SELECT count(*) FROM {table} WHERE {where}", params).fetchone()[0]


def recover(conn: psycopg.Connection, w: dict) -> str:
    """Wait out the current (short) lease and acquire the next epoch, as a recovering worker does."""
    expires = conn.execute(
        "SELECT expires_at - now() FROM run_leases WHERE run_id = %s AND superseded_at IS NULL",
        (w["run"],),
    ).fetchone()[0]
    if expires.total_seconds() > 0:
        conn.execute("SELECT pg_sleep(%s)", (expires.total_seconds() + 0.05,))
    return conn.execute(
        "SELECT acquire_run_lease(%s, 'recovering-worker', '1 hour'::interval)", (w["run"],)
    ).fetchone()[0]
