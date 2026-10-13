"""The live explanation pipeline (record §4.4 steps 1–7, §5.4).

Order, which is the specification:

1. bind: retrieve evidence at the job's cutoff, freeze the snapshot, build and store the canonical
   packet, register it, bind snapshot and packet to the queued job — before any inference (A-7);
2. reserve: begin_attempt inserts the attempt and reserves both ledgers, and its transaction
   COMMITS before the provider is called (A-24); a refusal defers the job, never classifies it (A-3);
3. call the provider with the bound packet's exact bytes;
4. retain the response bytes before parsing (A-41), then in one transaction record the artifact,
   settle the attempt, and either commit the explanation or take the bounded retry.

A retry re-sends the stored packet and never queries evidence again (A-6). A replay (run-scoped) job
is driven by a pipeline holding its run's lease capability (MR-C); the database refuses every step
without the current one (paths 131–135, 209). Nothing here formats a capability or a key.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING

import psycopg

from app.explain import canonical
from app.explain.client import ExplanationClient, ProviderResponse
from app.explain.evidence import EvidenceSource, record_snapshot
from app.explain.first_party import FIRST_PARTY_SOURCES
from app.explain.schema import SCHEMA_REF
from app.explain.validator import Attribution, Rejected, Usage, parse_envelope, validate
from app.ingest.payload_store import PayloadStore

if TYPE_CHECKING:
    from app.evaluation.lease import Capability

MAX_RETRIES = 3  # the explanation_jobs_retry_bound CHECK


@dataclass(frozen=True)
class PipelineConfig:
    price_ref: str = "unset"
    tokenizer_ref: str = canonical.UPPER_BOUND_TOKENIZER
    provider: str = "groq"
    model: str = "openai/gpt-oss-120b"
    deployment_id: str = "groq-openai-compatible"
    max_tokens: int = 4096
    input_margin_tokens: int = 256
    reservation_ttl: str = "10 minutes"
    min_citations: int = 1
    system_budget_ref: str = "system"
    account_budget_ref: str = "account:system"

    @property
    def model_ref(self) -> str:
        return canonical.model_ref(self.provider, self.model)


@dataclass(frozen=True)
class AttemptOutcome:
    outcome: str
    usage: Usage | None
    attribution: Attribution | None
    stop_reason: str | None


class ExplanationPipeline:
    def __init__(
        self,
        *,
        conn: psycopg.Connection,
        payload_store: PayloadStore,
        evidence_source: EvidenceSource,
        client: ExplanationClient,
        config: PipelineConfig | None = None,
        capability: Capability | None = None,
    ):
        self.conn = conn
        self.store = payload_store
        self.evidence = evidence_source
        self.client = client
        self.config = config or PipelineConfig()
        self._capability = capability  # None for live jobs; a run's lease capability for replay

    @property
    def _cap(self) -> str | None:
        return None if self._capability is None else self._capability.reveal()

    # --- jobs ---------------------------------------------------------------------------------

    def create_live_job(self, episode_id: int, revision: int, cutoff: datetime) -> int:
        """Idempotent per episode revision; attributed to the system analyst by the database."""
        c = self.config
        return self.conn.execute(
            "SELECT create_live_explanation_job(%s, %s, %s, %s, %s, %s, %s, %s)",
            (
                episode_id,
                revision,
                cutoff,
                c.system_budget_ref,
                c.account_budget_ref,
                canonical.PROMPT_REF,
                c.model_ref,
                SCHEMA_REF,
            ),
        ).fetchone()[0]

    def run(self, job: int) -> str:
        """Drive a queued job to a terminal state, or leave it queued only if never started."""
        while True:
            state, retries = self.conn.execute(
                "SELECT state, retry_count FROM explanation_jobs WHERE id = %s", (job,)
            ).fetchone()
            if state != "queued":
                return state
            self.bind(job)
            self._transition(job, "running")
            if not self._attempt(job, retries):
                continue  # the bounded retry returned the job to queued

    # --- step 1: bind ---------------------------------------------------------------------------

    def bind(self, job: int) -> None:
        """Step 1, idempotent: a bound job keeps its snapshot and packet for every retry."""
        if self.conn.execute(
            "SELECT 1 FROM explanation_job_evidence WHERE job_id = %s", (job,)
        ).fetchone():
            return  # a retry re-sends the bound packet; evidence is never queried again (A-6)
        row = self.conn.execute(
            "SELECT j.episode_id, j.episode_revision, j.cutoff_at, j.prompt_ref, j.model_ref, "
            "j.schema_ref, r.statistic, e.event_id, e.canonical_outcome_id, e.threshold_ref "
            "FROM explanation_jobs j JOIN episode_revisions r "
            "ON r.episode_id = j.episode_id AND r.revision = j.episode_revision "
            "JOIN episodes e ON e.id = j.episode_id WHERE j.id = %s",
            (job,),
        ).fetchone()
        episode, revision, cutoff, prompt_ref, model_ref, schema_ref = row[:6]
        if (prompt_ref, model_ref, schema_ref) != (
            canonical.PROMPT_REF,
            self.config.model_ref,
            SCHEMA_REF,
        ):
            raise ValueError(
                f"job {job} names a prompt, model or schema this pipeline does not render"
            )
        candidates = self.evidence.candidates(episode_id=episode, cutoff=cutoff)
        snapshot = record_snapshot(
            self.conn, self.store, candidates, cutoff=cutoff, query_ref=f"episode:{episode}"
        )
        items = [
            canonical.PromptItem(
                item,
                source,
                ref,
                title,
                available,
                self.store.read(payload).decode("utf-8", errors="replace"),
            )
            for item, source, ref, title, available, payload in self.conn.execute(
                "SELECT i.id, i.source_id, i.source_ref, i.title, i.available_at, i.payload_ref "
                "FROM evidence_snapshot_items s JOIN evidence_items i ON i.id = s.evidence_item_id "
                "WHERE s.snapshot_id = %s ORDER BY i.id",
                (snapshot,),
            ).fetchall()
        ]
        packet = canonical.build_request(
            model=self.config.model,
            max_tokens=self.config.max_tokens,
            cutoff=cutoff,
            discrepancy={
                "episode_id": episode,
                "episode_revision": revision,
                "statistic": str(row[6]),
                "event_id": row[7],
                "canonical_outcome_id": row[8],
                "threshold_ref": row[9],
            },
            items=items,
        )
        blob = self.store.put(packet)  # write-then-reference: the row is built from this value
        with self.conn.transaction():
            self.conn.execute(
                "INSERT INTO explanation_request_packets (packet_sha256, canonical_bytes, "
                "tokenizer_ref, token_count, prompt_ref, schema_ref, model_ref, counted_at) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, now()) ON CONFLICT DO NOTHING",
                (
                    blob.digest,
                    blob.size,
                    self.config.tokenizer_ref,
                    canonical.count_tokens(packet, self.config.tokenizer_ref),
                    prompt_ref,
                    schema_ref,
                    model_ref,
                ),
            )
            if self._capability is None:
                self.conn.execute(
                    "SELECT bind_job_evidence(%s, %s, %s)", (job, snapshot, blob.digest)
                )
            else:
                self.conn.execute(
                    "SELECT bind_job_evidence(%s, %s, %s, %s)",
                    (job, snapshot, blob.digest, self._cap),
                )

    def _bound(self, job: int) -> tuple[bytes, dict[int, datetime], datetime, bool]:
        payload_ref, snapshot, cutoff = self.conn.execute(
            "SELECT p.payload_ref, b.evidence_snapshot_id, b.cutoff_at FROM explanation_job_evidence b "
            "JOIN explanation_request_packets p ON p.packet_sha256 = b.packet_sha256 "
            "WHERE b.job_id = %s",
            (job,),
        ).fetchone()
        rows = self.conn.execute(
            "SELECT s.evidence_item_id, s.available_at, i.source_id FROM evidence_snapshot_items s "
            "JOIN evidence_items i ON i.id = s.evidence_item_id WHERE s.snapshot_id = %s",
            (snapshot,),
        ).fetchall()
        members = {item: available for item, available, _ in rows}
        first_party_only = all(source in FIRST_PARTY_SOURCES for _, _, source in rows)
        return self.store.read(payload_ref), members, cutoff, first_party_only

    # --- steps 2–4: reserve, call, settle --------------------------------------------------------------

    def _attempt(self, job: int, retries: int) -> bool:
        """One attempt. True when the job is terminal afterwards, False when it was requeued."""
        packet, members, cutoff, first_party_only = self._bound(job)
        if not getattr(self.client, "has_capacity", lambda: True)():
            # The process-level call cap is spent: nothing has been or will be sent, so nothing is
            # reserved, settled or charged; the stop is a visible deferral, never a result.
            self.defer(job, "local_call_cap")
            return True
        c = self.config
        try:
            with self.conn.transaction():  # COMMITS before the call (A-24)
                attempt = self.conn.execute(
                    "SELECT begin_attempt(%s, %s, 'attribution', %s, %s, %s, %s, %s, %s::interval)",
                    (
                        job,
                        self._cap,
                        c.deployment_id,
                        canonical.sha256(packet),
                        c.price_ref,
                        c.max_tokens,
                        c.input_margin_tokens,
                        c.reservation_ttl,
                    ),
                ).fetchone()[0]
        except psycopg.errors.CheckViolation as exc:
            limit = "budget_daily_usage_within_cap" in str(exc)
            self.defer(job, "daily_call_limit" if limit else "budget_exhausted")
            return True
        except psycopg.errors.ObjectNotInPrerequisiteState as exc:
            if "unreconciled fault" not in str(exc):
                raise
            self.defer(job, "budget_exhausted")
            return True

        response = self.client.complete(packet)
        blob = (
            self.store.put(response.body) if response.body is not None else None
        )  # before parsing
        result = self._classify(response, members, cutoff, first_party_only)
        with self.conn.transaction():
            if blob is not None:
                self.conn.execute(
                    "INSERT INTO llm_response_artifacts (response_sha256, byte_length, http_status, "
                    "received_at) VALUES (%s, %s, %s, now()) ON CONFLICT DO NOTHING",
                    (blob.digest, blob.size, response.http_status),
                )
            usage = result.usage
            self.conn.execute(
                "SELECT settle_attempt(%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (
                    job,
                    attempt,
                    self._cap,
                    result.outcome,
                    blob.digest if blob else None,
                    response.latency_ms,
                    result.stop_reason,
                    usage.input_tokens if usage else None,
                    usage.output_tokens if usage else None,
                    usage.reasoning_tokens if usage else None,
                ),
            )
            recorded = self.conn.execute(
                "SELECT outcome FROM explanation_attempt_results WHERE job_id = %s AND attempt_no = %s",
                (job, attempt),
            ).fetchone()[0]
            if recorded == "ok":
                a = result.attribution
                self.conn.execute(
                    "SELECT commit_explanation(%s, %s, %s, %s, %s, %s, %s::jsonb)",
                    (
                        job,
                        self._cap,
                        attempt,
                        a.classification,
                        a.confidence,
                        a.narrative,
                        json.dumps(
                            [
                                {"evidence_item_id": i, "quoted_span": span}
                                for i, span in a.citations
                            ]
                        ),
                    ),
                )
                return True
            if retries < MAX_RETRIES:
                self._transition(job, "queued")
                return False
            self._transition(job, "failed")
            return True

    def _classify(
        self,
        response: ProviderResponse,
        members: dict[int, datetime],
        cutoff: datetime,
        first_party_only: bool = False,
    ) -> AttemptOutcome:
        if response.failure == "timeout":
            return AttemptOutcome("timeout", None, None, None)
        if response.failure is not None or response.body is None:
            return AttemptOutcome("provider_error", None, None, None)
        try:
            content, usage = parse_envelope(response.body)
        except Rejected as exc:
            return AttemptOutcome(exc.outcome, None, None, None)
        stop = _stop_reason(response.body)
        try:
            attribution = validate(
                content,
                snapshot=members,
                cutoff=cutoff,
                min_citations=self.config.min_citations,
                first_party_only=first_party_only,
            )
        except Rejected as exc:
            return AttemptOutcome(exc.outcome, usage, None, stop)
        if usage is None:  # an ok result must carry auditable usage (A-37)
            return AttemptOutcome("invalid_output", None, None, stop)
        return AttemptOutcome("ok", usage, attribution, stop)

    def _transition(self, job: int, to: str, reason: str | None = None) -> None:
        self.conn.execute(
            "SELECT transition_explanation_job(%s, %s, %s, %s)", (job, self._cap, to, reason)
        )

    def defer(self, job: int, reason: str) -> None:
        self._transition(job, "deferred", reason)


def reclaim_expired(conn: psycopg.Connection, now: datetime | None = None) -> int:
    """Charge every expired, unsettled reservation at its full amount (A-8b)."""
    return conn.execute(
        "SELECT reclaim_expired_reservations(coalesce(%s::timestamptz, now()))", (now,)
    ).fetchone()[0]


def _stop_reason(body: bytes) -> str | None:
    try:
        reason = json.loads(body)["choices"][0].get("finish_reason")
    except (ValueError, KeyError, IndexError, TypeError, AttributeError):
        return None
    return reason if isinstance(reason, str) else None
