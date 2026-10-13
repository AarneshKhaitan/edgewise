"""Automatic explanation: the detector queues, one worker drains (record revision 2.13, 1 and 5).

The live detector calls `queue_live_job` in the transaction that produces a new live episode
revision, so a job exists exactly when its revision does — a worker restart loses nothing, and no
historical episode is ever backfilled. `create_live_explanation_job` keys jobs one per live episode
revision, so a repeated call returns the same job.

`drain` is the worker's loop body: every queued live job, oldest first, one at a time. Concurrency
is process-local — one worker, one job in flight — and is not a database-wide guarantee.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

import psycopg

from app.explain import canonical
from app.explain.schema import SCHEMA_REF


@dataclass(frozen=True)
class LiveJobRefs:
    """What a queued job names; the draining pipeline must render exactly these."""

    model_ref: str
    system_budget_ref: str = "system"
    account_budget_ref: str = "account:system"
    prompt_ref: str = canonical.PROMPT_REF
    schema_ref: str = SCHEMA_REF


def queue_live_job(
    conn: psycopg.Connection, episode_id: int, revision: int, cutoff: datetime, refs: LiveJobRefs
) -> int:
    return conn.execute(
        "SELECT create_live_explanation_job(%s, %s, %s, %s, %s, %s, %s, %s)",
        (
            episode_id,
            revision,
            cutoff,
            refs.system_budget_ref,
            refs.account_budget_ref,
            refs.prompt_ref,
            refs.model_ref,
            refs.schema_ref,
        ),
    ).fetchone()[0]


def queued_live_jobs(conn: psycopg.Connection) -> list[int]:
    """Live (run-less) jobs still queued, oldest first: what a starting worker recovers."""
    return [
        r[0]
        for r in conn.execute(
            "SELECT id FROM explanation_jobs WHERE run_id IS NULL AND state = 'queued' "
            "ORDER BY created_at, id"
        ).fetchall()
    ]


def drain(conn: psycopg.Connection, run: Callable[[int], str]) -> dict[int, str]:
    """Drive every queued live job to its state, serially. `run` is `ExplanationPipeline.run`."""
    return {job: run(job) for job in queued_live_jobs(conn)}
