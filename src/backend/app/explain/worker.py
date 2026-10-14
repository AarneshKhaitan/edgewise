"""The automatic explanation worker (record revision 2.13, decisions 1 and 5).

One process, one job at a time. It refuses to start unless `EDGEWISE_LLM_MAX_CONCURRENCY = 1`
(a process-local guarantee — nothing here is a database-wide control) and unless the operator has
set a hard per-process call cap. With the model path disabled it sends nothing and leaves every
job queued, so enabling it later recovers them. Each pass reclaims expired reservations, then
drains the queued live jobs, oldest first; a budget or daily-limit stop defers a job, never
resolves it. Evidence is first-party market data only.

The call cap (EDGEWISE_EXPLAIN_MAX_CALLS) has exactly two outcomes once spent (revision 2.13, row 8):
a job already in progress is stopped before its next provider call and deferred `local_call_cap`,
with no further attempt, reservation, settlement or charge; a different queued job that was never
started stays `queued`, untouched, for a future approved worker run.
"""

from __future__ import annotations

import os
import time
from collections.abc import Callable

import psycopg

from app.core.config import Settings
from app.evaluation.runner import BacktestRunner, RunnerConfig, queued_runs
from app.explain.budget import SYSTEM_ACCOUNT_BUDGET_REF, SYSTEM_BUDGET_REF
from app.explain.client import ExplanationClient, GroqClient
from app.explain.demo_news import CombinedEvidenceSource, DemoNewsEvidenceSource
from app.explain.first_party import FirstPartyEvidenceSource
from app.explain.g5a import DEFAULT_PACE_SECONDS, PacedClient, check_price
from app.explain.orchestration import LiveJobRefs, drain, queued_live_jobs
from app.explain.pipeline import ExplanationPipeline, PipelineConfig, reclaim_expired
from app.ingest.payload_store import PayloadStore

POLL_SECONDS = 5.0


class WorkerRefused(RuntimeError):
    """A start-up precondition failed; nothing was read, queued or sent."""


def pipeline_config(settings: Settings) -> PipelineConfig:
    return PipelineConfig(
        price_ref=settings.llm_price_ref or "unset",
        tokenizer_ref=settings.llm_tokenizer_ref or PipelineConfig.tokenizer_ref,
        provider=settings.llm_provider,
        model=settings.llm_model,
        max_tokens=settings.llm_max_tokens,
        input_margin_tokens=settings.llm_input_margin_tokens,
        system_budget_ref=SYSTEM_BUDGET_REF,
        account_budget_ref=SYSTEM_ACCOUNT_BUDGET_REF,
    )


def live_job_refs(settings: Settings) -> LiveJobRefs:
    """What the live detector stamps on a job: exactly what this worker renders."""
    return LiveJobRefs(model_ref=pipeline_config(settings).model_ref)


def detector_explain_refs(settings: Settings) -> LiveJobRefs | None:
    """What the live detector stamps on queued jobs, or None: it queues only when the operator
    sets EDGEWISE_DETECT_QUEUE_EXPLANATIONS=1, so no existing detection path changes by default."""
    if os.environ.get("EDGEWISE_DETECT_QUEUE_EXPLANATIONS", "").strip() != "1":
        return None
    return live_job_refs(settings)


def check_startup(settings: Settings, max_calls: int | None) -> None:
    if settings.llm_max_concurrency != 1:
        raise WorkerRefused(
            "the explanation worker runs one job at a time: EDGEWISE_LLM_MAX_CONCURRENCY must be 1"
        )
    if max_calls is None or max_calls < 1:
        raise WorkerRefused("set EDGEWISE_EXPLAIN_MAX_CALLS to the approved provider-call cap")
    if not settings.database_url or not settings.blob_uri:
        raise WorkerRefused(
            "the explanation worker needs EDGEWISE_DATABASE_URL and EDGEWISE_BLOB_URI"
        )


MIN_PACE_SECONDS = 10.0  # below this two requests can land in one rate-limit minute window


def pace_seconds_from(raw: str | None) -> float:
    """EDGEWISE_EXPLAIN_PACE_SECONDS: the gap between provider calls. Unset keeps the G5a default;
    a value below the floor or not a number refuses to start rather than risk a 429 burst."""
    if raw is None or not raw.strip():
        return DEFAULT_PACE_SECONDS
    try:
        pace = float(raw)
    except ValueError:
        pace = -1.0
    if not pace >= MIN_PACE_SECONDS:
        raise WorkerRefused(f"EDGEWISE_EXPLAIN_PACE_SECONDS must be at least {MIN_PACE_SECONDS:g}")
    return pace


def check_spend_preconditions(conn: psycopg.Connection, settings: Settings) -> None:
    """As G5a: a recorded, non-placeholder D5 price, and both ledgers already configured by the
    operator — the worker never creates a spend cap for itself."""
    check_price(conn, settings)
    present = {
        r[0]
        for r in conn.execute(
            "SELECT budget_ref FROM budget_ledger WHERE budget_ref IN (%s, %s)",
            (SYSTEM_BUDGET_REF, SYSTEM_ACCOUNT_BUDGET_REF),
        ).fetchall()
    }
    if present != {SYSTEM_BUDGET_REF, SYSTEM_ACCOUNT_BUDGET_REF}:
        raise WorkerRefused("configure the system and system-account ledgers before enabling spend")


def evidence_source(conn: psycopg.Connection) -> CombinedEvidenceSource:
    """First-party market data for every episode; simulated news only for demo episodes (row 8)."""
    return CombinedEvidenceSource(FirstPartyEvidenceSource(conn), DemoNewsEvidenceSource(conn))


def run_pass(
    conn: psycopg.Connection, store: PayloadStore, client: PacedClient, settings: Settings
) -> dict[int, str]:
    """One drain: every queued live job, serially, while the call cap allows another job."""
    reclaim_expired(conn)
    pipeline = ExplanationPipeline(
        conn=conn,
        payload_store=store,
        evidence_source=evidence_source(conn),
        client=client,
        config=pipeline_config(settings),
    )

    def run(job: int) -> str:
        if client.calls >= client.max_calls:
            return "queued"  # never started: stays queued for a future approved worker run
        return pipeline.run(job)

    return drain(conn, run)


def run_backtests(
    conn: psycopg.Connection,
    store: PayloadStore,
    client: PacedClient | None,
    settings: Settings,
) -> dict[int, str]:
    """Queued backtests started from the dashboard, oldest first, one at a time (rev 2.14, row 2).

    With no client -- the model switched off -- every case is deferred `provider_unavailable`,
    never classified and never sent (§5.4). With the capped client, a run is started only while
    the cap allows another call; once spent, the remaining runs stay queued for a later approved
    run, exactly as live jobs do.
    """
    runner = BacktestRunner(
        conn=conn,
        payload_store=store,
        evidence_source=evidence_source(conn),
        client=client,
        config=RunnerConfig(pipeline=pipeline_config(settings)),
    )
    done = {}
    for run in queued_runs(conn):
        if client is not None and not client.has_capacity():
            done[run] = "queued"
            continue
        done[run] = runner.run(run)
    return done


def run_explain_worker(
    settings: Settings,
    *,
    max_calls: int | None,
    stop_requested: Callable[[], bool],
    log,
    client: ExplanationClient | None = None,
    pace_seconds: float = DEFAULT_PACE_SECONDS,
    poll_seconds: float = POLL_SECONDS,
) -> None:
    check_startup(settings, max_calls)
    store = PayloadStore.from_uri(settings.blob_uri)
    url = settings.database_url.replace("postgresql+psycopg://", "postgresql://", 1)

    def idle() -> None:
        deadline = time.monotonic() + poll_seconds
        while not stop_requested() and time.monotonic() < deadline:
            time.sleep(0.2)

    if not settings.llm_enabled:
        log.info("explain.disabled", reason="EDGEWISE_LLM_ENABLED is false; live jobs stay queued")
        if stop_requested():
            return
        with psycopg.connect(url, autocommit=True) as conn:
            while not stop_requested():  # backtests still run: every case deferred, nothing sent
                runs = run_backtests(conn, store, None, settings)
                if runs:
                    log.info("backtest.pass", runs=len(runs), model="disabled")
                idle()
        return
    paced = PacedClient(client or GroqClient(settings), pace=pace_seconds, max_calls=max_calls)
    with psycopg.connect(url, autocommit=True) as conn:
        check_spend_preconditions(conn, settings)
        log.info("explain.recovering", queued=len(queued_live_jobs(conn)))
        while not stop_requested():
            states = run_pass(conn, store, paced, settings)
            if states:
                log.info("explain.pass", jobs=len(states), calls=paced.calls)
            runs = run_backtests(conn, store, paced, settings)
            if runs:
                log.info("backtest.pass", runs=len(runs), calls=paced.calls)
            idle()
