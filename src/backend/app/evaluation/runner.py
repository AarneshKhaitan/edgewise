"""The backtest runner (record §7.1–§7.2, Build Plan §15).

One run, serially: start it (its manifest was finalised at creation), take the lease, then for
each case in discrepancy order create the run-scoped job at the case's own cutoff, bind its
evidence, bind the case, drive the job, and record the case's outcome. Then the metrics, then the
terminal transition — `completed` only when every case settled, otherwise `partial`.

Every write goes through a procedure that checks the capability under the lease's lock, so a
worker that lost its lease to a recovery is refused by the database rather than trusted to stop.
Replay reads stored data only: the evidence source is injected, and with no model client the job
is deferred, never classified and never sent anywhere (§5.4, A-6).
"""

from __future__ import annotations

from dataclasses import dataclass, field

import psycopg

from app.evaluation import metrics
from app.evaluation.lease import Capability
from app.explain import canonical
from app.explain.client import ExplanationClient
from app.explain.evidence import EvidenceSource
from app.explain.pipeline import ExplanationPipeline, PipelineConfig
from app.explain.schema import SCHEMA_REF
from app.ingest.payload_store import PayloadStore


def account_budget_ref(analyst_id: int) -> str:
    """The requesting analyst's own ledger: replay spend is charged to whoever asked (RES-01)."""
    return f"account:{analyst_id}"


@dataclass(frozen=True)
class RunnerConfig:
    owner_label: str = "backtest-worker"
    lease_ttl: str = "15 minutes"
    pipeline: PipelineConfig = field(default_factory=PipelineConfig)


class BacktestRunner:
    def __init__(
        self,
        *,
        conn: psycopg.Connection,
        payload_store: PayloadStore,
        evidence_source: EvidenceSource,
        client: ExplanationClient | None,
        config: RunnerConfig | None = None,
    ):
        self.conn = conn  # autocommit: each procedure call is its own transaction
        self.store = payload_store
        self.evidence = evidence_source
        self.client = client
        self.config = config or RunnerConfig()

    def run(self, run_id: int) -> str:
        """Drive one run to a terminal state; returns it. A terminal run is left untouched."""
        state = self._state(run_id)
        if state == "queued":
            self.conn.execute("SELECT start_backtest_run(%s)", (run_id,))
        elif state != "running":
            return state
        capability = Capability(
            self.conn.execute(
                "SELECT acquire_run_lease(%s, %s, %s::interval)",
                (run_id, self.config.owner_label, self.config.lease_ttl),
            ).fetchone()[0]
        )
        try:
            requested_by, cases = self._cases(run_id)
            pipeline = ExplanationPipeline(
                conn=self.conn,
                payload_store=self.store,
                evidence_source=self.evidence,
                client=self.client,  # type: ignore[arg-type]  # never called when None
                config=self.config.pipeline,
                capability=capability,
            )
            for case_key in cases:
                self._case(run_id, capability, pipeline, case_key, requested_by)
            self._metrics(run_id, capability)
            final = "completed" if self._unsettled(run_id) == 0 else "partial"
            self._terminalize(run_id, capability, final, None)
        except Exception as exc:
            self._fail(run_id, capability, type(exc).__name__)
            raise
        return self._state(run_id)

    # --- per case ---------------------------------------------------------------------------------

    def _case(
        self,
        run_id: int,
        capability: Capability,
        pipeline: ExplanationPipeline,
        case_key: str,
        requested_by: int,
    ) -> None:
        if self.conn.execute(
            "SELECT 1 FROM run_case_results WHERE run_id = %s AND case_key = %s", (run_id, case_key)
        ).fetchone():
            return  # settled before a recovery: results survive and are never redone (C-11)
        bound = self.conn.execute(
            "SELECT explanation_job_id FROM run_case_inputs WHERE run_id = %s AND case_key = %s",
            (run_id, case_key),
        ).fetchone()
        if bound is None:
            job = self.conn.execute(
                "SELECT create_run_explanation_job(%s, %s, %s, %s, %s, %s, %s, %s)",
                (
                    run_id,
                    capability.reveal(),
                    case_key,
                    self.config.pipeline.system_budget_ref,
                    account_budget_ref(requested_by),
                    canonical.PROMPT_REF,
                    self.config.pipeline.model_ref,
                    SCHEMA_REF,
                ),
            ).fetchone()[0]
            pipeline.bind(job)  # the snapshot at the CASE's cutoff, bound before any inference
            self.conn.execute(
                "SELECT bind_case(%s, %s, %s, %s)", (run_id, capability.reveal(), case_key, job)
            )
        else:
            job = bound[0]
        state = self._drive(pipeline, job)
        outcome = self._outcome(job, state)
        if outcome is not None:
            self.conn.execute(
                "SELECT record_case_result(%s, %s, %s, %s)",
                (run_id, capability.reveal(), case_key, outcome),
            )

    def _drive(self, pipeline: ExplanationPipeline, job: int) -> str:
        epoch_current = self.conn.execute(
            "SELECT j.epoch = l.epoch FROM explanation_jobs j JOIN run_leases l "
            "ON l.run_id = j.run_id AND l.superseded_at IS NULL WHERE j.id = %s",
            (job,),
        ).fetchone()
        state = self.conn.execute(
            "SELECT state FROM explanation_jobs WHERE id = %s", (job,)
        ).fetchone()[0]
        if state not in ("queued", "running"):
            return state
        if not (epoch_current and epoch_current[0]):
            return "lost"  # bound under a lost epoch: the database refuses every further step
        if self.client is None:  # the model path is disabled: defer, never classify
            if state == "running":  # interrupted mid-attempt; the reclaim settles its reservation
                return "lost"
            pipeline.defer(job, "provider_unavailable")
            return "deferred"
        return pipeline.run(job)

    def _outcome(self, job: int, state: str) -> str | None:
        if state == "done":
            return self.conn.execute(
                "SELECT classification FROM explanations WHERE job_id = %s", (job,)
            ).fetchone()[0]
        if state in ("deferred", "failed"):
            return state
        if state == "lost":
            return "failed"  # it can never finish: scored as a failure (QP M4), not hidden
        return None

    # --- the run ----------------------------------------------------------------------------------

    def _state(self, run_id: int) -> str:
        row = self.conn.execute(
            "SELECT state FROM backtest_runs WHERE id = %s", (run_id,)
        ).fetchone()
        if row is None:
            raise LookupError(f"no such run {run_id}")
        return row[0]

    def _cases(self, run_id: int) -> tuple[int, list[str]]:
        rows = self.conn.execute(
            "SELECT r.requested_by, c.case_key FROM backtest_runs r JOIN eval_cases c "
            "ON c.dataset_id = r.dataset_id WHERE r.id = %s ORDER BY c.discrepancy_id",
            (run_id,),
        ).fetchall()
        return rows[0][0], [key for _, key in rows]

    def _unsettled(self, run_id: int) -> int:
        return self.conn.execute(
            "SELECT count(*) FROM backtest_runs r JOIN eval_cases c ON c.dataset_id = r.dataset_id "
            "WHERE r.id = %s AND NOT EXISTS (SELECT 1 FROM run_case_results x "
            "WHERE x.run_id = r.id AND x.case_key = c.case_key)",
            (run_id,),
        ).fetchone()[0]

    def _metrics(self, run_id: int, capability: Capability) -> None:
        cases = self.conn.execute(
            "SELECT c.reference, x.outcome_class FROM backtest_runs r JOIN eval_cases c "
            "ON c.dataset_id = r.dataset_id LEFT JOIN run_case_results x "
            "ON x.run_id = r.id AND x.case_key = c.case_key WHERE r.id = %s",
            (run_id,),
        ).fetchall()
        recorded = {
            name
            for (name,) in self.conn.execute(
                "SELECT metric FROM backtest_results WHERE run_id = %s", (run_id,)
            ).fetchall()
        }
        for m in metrics.compute(cases):
            if m.name in recorded:
                continue
            self.conn.execute(
                "SELECT record_backtest_result(%s, %s, %s, %s, %s, %s, %s)",
                (
                    run_id,
                    capability.reveal(),
                    m.name,
                    m.numerator,
                    m.denominator,
                    m.value,
                    metrics.METHOD_VERSION,
                ),
            )

    def _terminalize(self, run_id: int, capability: Capability, state: str, reason: str | None):
        self.conn.execute(
            "SELECT terminalize_run(%s, %s, %s, %s)", (run_id, capability.reveal(), state, reason)
        )

    def _fail(self, run_id: int, capability: Capability, reason: str) -> None:
        """Interrupted work is retained: `partial` with some results, `failed` with none."""
        try:
            settled = self.conn.execute(
                "SELECT count(*) FROM run_case_results WHERE run_id = %s", (run_id,)
            ).fetchone()[0]
            self._terminalize(run_id, capability, "partial" if settled else "failed", reason)
        except psycopg.Error:
            pass  # the lease was lost: the recovering worker owns the run now


def queued_runs(conn: psycopg.Connection) -> list[int]:
    """Runs to work on, oldest first: queued ones, and running ones whose lease has lapsed."""
    return [
        rid
        for (rid,) in conn.execute(
            "SELECT r.id FROM backtest_runs r WHERE r.state = 'queued' OR (r.state = 'running' "
            "AND NOT EXISTS (SELECT 1 FROM run_leases l WHERE l.run_id = r.id "
            "AND l.superseded_at IS NULL AND l.expires_at > now())) ORDER BY r.id"
        ).fetchall()
    ]
