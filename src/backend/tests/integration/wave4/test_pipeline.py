"""The live explanation pipeline against a fake provider: ordering, outcomes and budget stops.

WAVE-04-ACCEPTANCE §4.4 steps 1–7, §5.4; criteria A-3 (written first), A-5, A-6, A-7, A-13, A-24,
A-41. No real provider is called and no credential is read: every response is a FakeClient's.
"""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime

import psycopg
import pytest

from app.explain.budget import configure_budgets, record_price
from app.explain.client import ProviderResponse
from app.explain.evidence import EvidenceCandidate, FixtureEvidenceSource
from app.explain.pipeline import ExplanationPipeline, PipelineConfig, reclaim_expired
from app.ingest.payload_store import PayloadStore
from tests.support import explain as x
from tests.support.db import connect
from tests.support.explain_fakes import FakeClient, attribution, completion, ok

pytestmark = [
    pytest.mark.requires_services,
    pytest.mark.req("FR-16", "VAL-03", "VAL-05", "RES-01", level="foundation"),
]

CUTOFF = datetime(2026, 10, 9, 12, tzinfo=UTC)
CONFIG = PipelineConfig(price_ref="groq-test-p1")


def _candidate(n: int, *, observed: datetime | None = None, published=None) -> EvidenceCandidate:
    return EvidenceCandidate(
        source_id="fixture-news",
        source_ref=f"item-{n}",
        title=f"Item {n}",
        body=f"Evidence body {n}".encode(),
        published_at=published,
        first_observed_at=observed or datetime(2026, 10, 9, 10, tzinfo=UTC),
    )


@pytest.fixture
def world(fresh_db, tmp_path):
    with psycopg.connect(fresh_db, autocommit=True) as conn:
        configure_budgets(conn, cap_cents=1000, daily_calls=25)
        record_price(
            conn,
            price_ref="groq-test-p1",
            provider="groq",
            model_id="openai/gpt-oss-120b",
            input_cents_per_mtok=15,
            output_cents_per_mtok=75,
            source="placeholder rates from the acceptance record, not a quoted price",
        )
        yield conn, PayloadStore(tmp_path / "payloads"), fresh_db


def _pipeline(conn, store, client, items, config=CONFIG):
    source = FixtureEvidenceSource(items)
    return ExplanationPipeline(
        conn=conn, payload_store=store, evidence_source=source, client=client, config=config
    ), source


def _job(pipeline, conn) -> int:
    return pipeline.create_live_job(*x.episode_revision(conn), CUTOFF)


def _evidence_ids(conn) -> list[int]:
    return [r[0] for r in conn.execute("SELECT id FROM evidence_items ORDER BY id").fetchall()]


def test_a3_a_budget_stop_defers_and_never_classifies(fresh_db, tmp_path):
    """Written first. An exhausted budget is an operational state, never `unresolved`."""
    with psycopg.connect(fresh_db, autocommit=True) as conn:
        configure_budgets(conn, cap_cents=0, daily_calls=25)
        record_price(
            conn,
            price_ref="groq-test-p1",
            provider="groq",
            model_id="openai/gpt-oss-120b",
            input_cents_per_mtok=15,
            output_cents_per_mtok=75,
            source="placeholder",
        )
        client = FakeClient()
        pipeline, _ = _pipeline(conn, PayloadStore(tmp_path / "p"), client, [_candidate(1)])
        job = _job(pipeline, conn)
        assert pipeline.run(job) == "deferred"
        assert conn.execute(
            "SELECT state, defer_reason FROM explanation_jobs WHERE id = %s", (job,)
        ).fetchone() == ("deferred", "budget_exhausted")
        assert x.count(conn, "explanation_attempts", "job_id = %s", (job,)) == 0
        assert x.count(conn, "explanations", "job_id = %s", (job,)) == 0
        assert client.calls == []


def test_the_live_path_commits_a_cited_explanation_and_retains_both_artifacts(world):
    conn, store, _ = world
    client = FakeClient()
    pipeline, _ = _pipeline(conn, store, client, [_candidate(1), _candidate(2)])
    job = _job(pipeline, conn)
    pipeline._bind_if_needed(job)  # bind first, so the scripted response can cite real ids
    ids = _evidence_ids(conn)
    client.responses.append(ok(completion(attribution(ids[:1]))))
    assert pipeline.run(job) == "done"
    assert conn.execute(
        "SELECT classification, confidence, citation_count FROM explanations WHERE job_id = %s",
        (job,),
    ).fetchone()[0::2] == ("information_driven", 1)
    assert conn.execute(
        "SELECT evidence_item_id, cited_ordinal FROM explanation_evidence WHERE job_id = %s", (job,)
    ).fetchall() == [(ids[0], 1)]
    # A-41: the exact request and response are retained and re-hash to their keys
    packet_ref, packet_key, size = conn.execute(
        "SELECT p.payload_ref, p.packet_sha256, p.canonical_bytes FROM explanation_job_evidence b "
        "JOIN explanation_request_packets p USING (packet_sha256) WHERE b.job_id = %s",
        (job,),
    ).fetchone()
    sent = store.read(packet_ref)
    assert hashlib.sha256(sent).digest() == bytes(packet_key) and len(sent) == size
    assert client.calls == [sent]  # the bound packet IS the request sent
    response_ref = conn.execute(
        "SELECT a.payload_ref FROM explanation_attempt_results r JOIN llm_response_artifacts a "
        "USING (response_sha256) WHERE r.job_id = %s",
        (job,),
    ).fetchone()[0]
    assert store.read(response_ref) == completion(attribution(ids[:1]))
    assert b'"tools"' not in sent and b"tool_choice" not in sent  # A-20


def test_a24_the_reservation_is_committed_before_the_provider_is_called(world):
    conn, store, url = world
    seen = {}

    def inspect(_body: bytes) -> None:
        with connect(url, autocommit=True) as other:  # a different session sees only commits
            seen["attempts"] = other.execute(
                "SELECT count(*) FROM explanation_attempts"
            ).fetchone()[0]
            seen["reservations"] = other.execute(
                "SELECT count(*) FROM budget_reservations"
            ).fetchone()[0]

    client = FakeClient(on_call=inspect)
    pipeline, _ = _pipeline(conn, store, client, [_candidate(1)])
    job = _job(pipeline, conn)
    pipeline._bind_if_needed(job)
    client.responses.append(ok(completion(attribution(_evidence_ids(conn)))))
    assert pipeline.run(job) == "done"
    assert seen == {"attempts": 1, "reservations": 1}


def test_a5_invalid_output_retries_within_its_bound_and_ends_failed_not_unresolved(world):
    conn, store, _ = world
    client = FakeClient([ok(completion("not json at all")) for _ in range(4)])
    pipeline, source = _pipeline(conn, store, client, [_candidate(1)])
    job = _job(pipeline, conn)
    assert pipeline.run(job) == "failed"
    assert conn.execute(
        "SELECT retry_count FROM explanation_jobs WHERE id = %s", (job,)
    ).fetchone() == (3,)
    assert [
        r[0]
        for r in conn.execute(
            "SELECT outcome FROM explanation_attempt_results WHERE job_id = %s ORDER BY attempt_no",
            (job,),
        ).fetchall()
    ] == ["invalid_output"] * 4
    assert x.count(conn, "explanations", "job_id = %s", (job,)) == 0
    assert source.queries == 1  # A-6: retries re-send the bound packet, never re-query evidence
    assert len(set(client.calls)) == 1


def test_a6_a_retry_sends_the_same_bound_packet_without_querying_evidence(world):
    conn, store, _ = world
    client = FakeClient()
    pipeline, source = _pipeline(conn, store, client, [_candidate(1)])
    job = _job(pipeline, conn)
    pipeline._bind_if_needed(job)
    ids = _evidence_ids(conn)
    client.responses += [
        ProviderResponse(None, None, 30000, "timeout"),
        ok(completion(attribution(ids))),
    ]
    assert pipeline.run(job) == "done"
    assert source.queries == 1 and len(client.calls) == 2 and client.calls[0] == client.calls[1]
    assert conn.execute(
        "SELECT outcome, response_sha256 IS NULL FROM explanation_attempt_results WHERE job_id = %s "
        "ORDER BY attempt_no",
        (job,),
    ).fetchall() == [("timeout", True), ("ok", False)]


def test_a13_evidence_first_available_after_the_cutoff_never_enters_the_snapshot(world):
    conn, store, _ = world
    late = _candidate(2, observed=datetime(2026, 10, 9, 13, tzinfo=UTC))
    published_late = _candidate(3, published=datetime(2026, 10, 9, 14, tzinfo=UTC))
    client = FakeClient()
    pipeline, _ = _pipeline(conn, store, client, [_candidate(1), late, published_late])
    job = _job(pipeline, conn)
    pipeline._bind_if_needed(job)
    assert conn.execute(
        "SELECT i.source_ref FROM explanation_job_evidence b JOIN evidence_snapshot_items s "
        "ON s.snapshot_id = b.evidence_snapshot_id JOIN evidence_items i ON i.id = s.evidence_item_id "
        "WHERE b.job_id = %s",
        (job,),
    ).fetchall() == [("item-1",)]


def test_a_citation_outside_the_bound_snapshot_is_citation_invalid(world):
    conn, store, _ = world
    client = FakeClient([ok(completion(attribution([987654]))) for _ in range(4)])
    pipeline, _ = _pipeline(conn, store, client, [_candidate(1)])
    job = _job(pipeline, conn)
    assert pipeline.run(job) == "failed"
    assert (
        x.count(
            conn,
            "explanation_attempt_results",
            "job_id = %s AND outcome = 'citation_invalid'",
            (job,),
        )
        == 4
    )


def test_unresolved_is_a_committed_result_with_no_confidence(world):
    conn, store, _ = world
    client = FakeClient([ok(completion(attribution([], classification="unresolved")))])
    pipeline, _ = _pipeline(conn, store, client, [_candidate(1)])
    job = _job(pipeline, conn)
    assert pipeline.run(job) == "done"
    assert conn.execute(
        "SELECT classification, confidence FROM explanations WHERE job_id = %s", (job,)
    ).fetchone() == ("unresolved", None)


def test_an_over_bound_response_is_recorded_and_the_faulted_budget_defers_the_retry(world):
    conn, store, _ = world
    huge = {"prompt_tokens": 2000, "completion_tokens": 90000}
    client = FakeClient()
    pipeline, _ = _pipeline(conn, store, client, [_candidate(1)])
    job = _job(pipeline, conn)
    pipeline._bind_if_needed(job)
    client.responses.append(ok(completion(attribution(_evidence_ids(conn)), usage=huge)))
    assert pipeline.run(job) == "deferred"
    assert conn.execute(
        "SELECT outcome, exceeds_bound FROM explanation_attempt_results WHERE job_id = %s", (job,)
    ).fetchone() == ("over_bound", True)
    assert conn.execute(
        "SELECT defer_reason FROM explanation_jobs WHERE id = %s", (job,)
    ).fetchone() == ("budget_exhausted",)
    assert x.count(conn, "budget_ledger", "fault_state = 'capped_underrecorded'") == 2


def test_the_daily_call_limit_defers(fresh_db, tmp_path):
    with psycopg.connect(fresh_db, autocommit=True) as conn:
        configure_budgets(conn, cap_cents=1000, daily_calls=0)
        record_price(
            conn,
            price_ref="groq-test-p1",
            provider="groq",
            model_id="openai/gpt-oss-120b",
            input_cents_per_mtok=15,
            output_cents_per_mtok=75,
            source="placeholder",
        )
        client = FakeClient()
        pipeline, _ = _pipeline(conn, PayloadStore(tmp_path / "p"), client, [_candidate(1)])
        job = _job(pipeline, conn)
        assert pipeline.run(job) == "deferred"
        assert conn.execute(
            "SELECT defer_reason FROM explanation_jobs WHERE id = %s", (job,)
        ).fetchone() == ("daily_call_limit",)
        assert client.calls == []


def test_a_job_for_another_prompt_version_is_not_rendered(world):
    conn, store, _ = world
    pipeline, _ = _pipeline(conn, store, FakeClient(), [_candidate(1)])
    job = conn.execute(
        "SELECT create_live_explanation_job(%s, %s, %s, 'system', 'account:system', 'prompt-v0', "
        "%s, %s)",
        (*x.episode_revision(conn), CUTOFF, CONFIG.model_ref, "attribution-schema-v1"),
    ).fetchone()[0]
    with pytest.raises(ValueError, match="does not render"):
        pipeline.run(job)
    assert x.count(conn, "explanation_job_evidence", "job_id = %s", (job,)) == 0


def test_the_reclaimer_charges_an_abandoned_call_in_full_and_requeues_its_job(world):
    """A-8b through the pipeline's own wrapper: a worker that died mid-call left an attempt and a
    reservation and nothing else."""
    conn, store, _ = world
    pipeline, _ = _pipeline(conn, store, FakeClient(), [_candidate(1)])
    job = _job(pipeline, conn)
    pipeline._bind_if_needed(job)
    pipeline._transition(job, "running")
    conn.execute(
        "SELECT begin_attempt(%s, NULL, 'attribution', 'd', %s, 'groq-test-p1', 4096, 256, "
        "'1 minute')",
        (job, hashlib.sha256(b"crashed").digest()),
    )
    assert reclaim_expired(conn) == 0  # not yet expired
    assert reclaim_expired(conn, datetime(2099, 1, 1, tzinfo=UTC)) == 1
    charge, amount = conn.execute(
        "SELECT ledger_charge_cents, amount_cents FROM budget_reservation_settlements "
        "WHERE job_id = %s",
        (job,),
    ).fetchone()
    assert charge == amount
    assert conn.execute(
        "SELECT state, retry_count FROM explanation_jobs WHERE id = %s", (job,)
    ).fetchone() == ("queued", 1)
